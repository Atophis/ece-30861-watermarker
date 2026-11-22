"""Opt-in checks for the companion survey/audio interface.

This profile is intentionally separate from the default optional-text contract.
Images and video submit survey fields and must recover the independently known
14-byte hexadecimal survey vectors. Audio submits only the file: its detected
marker is checked, but it has no asserted custom-text or survey payload mapping.
The shared strict response, error, job, download, and media assertions remain in
force, so a reachable but incompatible target produces visible failed cases.
"""

from array import array
from functools import lru_cache, partial
from io import BytesIO
import math
import random
import subprocess
import sys
import wave

import imageio_ffmpeg

from .cases import download, fixture as default_fixture, validate_result
from .checks import (
    check_health, check_job_schema, check_missing_job, expect_json,
    expect_project_error, image_file, job_link, require,
)
from .shared_cases import build_shared_cases


PROFILE = "companion-survey-v1"
SURVEY_VECTORS = (
    ("both", ("stable_diffusion", "firefly"), "03020305000059e8ed687f6d5776"),
    ("generated", ("openai", "google", "other"), "01030106fe000b30df3242e8f87f"),
)
# These fixed vectors come from the existing cross-team survey cases. They are
# not computed with the target's encoder, avoiding a circular round-trip check.


@lru_cache(maxsize=1)
def wav_sample():
    """A deterministic, nonsilent ten-second 48 kHz mono recording.

    The default profile's quarter-second silent fixture is not sufficient for
    the companion's audio verification. Mixed tones, a chirp, and low-level
    seeded noise provide a reproducible recording without external assets.
    """
    sample_rate = 48_000
    seconds = 10
    noise = random.Random(30861)
    samples = array("h")
    for index in range(sample_rate * seconds):
        time = index / sample_rate
        envelope = min(1.0, time / 0.1, (seconds - time) / 0.1)
        value = (
            0.24 * math.sin(2 * math.pi * 220 * time)
            + 0.17 * math.sin(2 * math.pi * (440 * time + 15 * time * time))
            + 0.10 * math.sin(2 * math.pi * 880 * time)
            + 0.02 * noise.uniform(-1, 1)
        )
        samples.append(round(32767 * envelope * value))
    if sys.byteorder != "little":
        samples.byteswap()
    output = BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setparams((1, 2, sample_rate, 0, "NONE", "uncompressed"))
        audio.writeframes(samples.tobytes())
    return output.getvalue()


@lru_cache(maxsize=5)
def fixture(fmt):
    """Return ``(filename, bytes, MIME)`` for a supported profile format."""
    if fmt in ("PNG", "JPEG"):
        # 128 x 96 meets the companion's documented 96-pixel minimum.
        return image_file(fmt)
    if fmt == "WAV":
        return "sample.wav", wav_sample(), "audio/wav"
    if fmt == "MP3":
        result = subprocess.run(
            [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-f", "wav", "-i", "pipe:0",
             "-codec:a", "libmp3lame", "-b:a", "192k", "-f", "mp3", "pipe:1"],
            input=wav_sample(), capture_output=True, check=True, timeout=10,
        )
        return "sample.mp3", result.stdout, "audio/mpeg"
    if fmt == "MP4":
        # Use the same bundled MP4 as the original suite. A generated 128px
        # clip failed the companion's internal verification; that observation
        # remains in the initial live report rather than changing expectations.
        return default_fixture("MP4")
    raise ValueError(f"Unsupported companion fixture format: {fmt}")


def survey_fields(vector):
    status, tools, _payload = vector
    return [("ai_status", status), *(("ai_tools", tool) for tool in tools)]


def submit(client, media, vector=None):
    fields = survey_fields(vector) if vector is not None else []
    response = client.request("POST", "/watermark-jobs", fields=fields, file=media)
    job = expect_json(response, 202, "Create companion job")
    check_job_schema(job, "Create companion job", media[2].split("/")[0])
    path = job_link(client, response.headers.get("Location"),
                    "/watermark-jobs/" + job["id"], "Create companion job")
    return job["id"], path


def check_detection(client, media, marked, vector=None):
    result = expect_json(client.request("POST", "/detect", file=media), 200, "Detect companion watermark")
    require(result.get("detected") is marked,
            f"Expected detected={marked} for companion {media[0]}.")
    require(result.get("mediaKind") == media[2].split("/")[0],
            "Companion detection returned the wrong mediaKind.")
    confidence = result.get("confidence")
    require(type(confidence) in (int, float) and 0 <= confidence <= 1,
            "Companion detection confidence must be a number between zero and one.")
    if not marked:
        require(result.get("payload") is None, "A clean fixture returned a watermark payload.")
    elif vector is not None:
        status, tools, expected_payload = vector
        require(result.get("payload") == expected_payload,
                "Companion detection payload did not match the independent survey vector.")
        if "ai_status" in result:
            require(result["ai_status"] == status, "Companion detection returned the wrong ai_status.")
        if "ai_tools" in result:
            require(result["ai_tools"] == list(tools), "Companion detection returned the wrong ai_tools.")
    # Audio uses the companion's own binary marker, not optional custom text.
    # No audio payload mapping is claimed by this explicitly selected profile.
    return result


def roundtrip(client, fmt):
    media = fixture(fmt)
    vector = SURVEY_VECTORS[1] if fmt == "JPEG" else SURVEY_VECTORS[0] if fmt in ("PNG", "MP4") else None
    check_detection(client, media, False)
    options = {"accepted_mime_types": ("audio/wav", "audio/x-wav")} if fmt == "WAV" else {}
    marked = download(client, media, *submit(client, media, vector), **options)
    validate_result(fmt, marked[0], marked[1])
    require(marked[1] != media[1], "The marked download has the same bytes as the clean fixture.")
    check_detection(client, marked, True, vector)
    meaning = "the independent survey payload" if vector is not None else "its audio marker (no custom-text assertion)"
    mime_note = " The compatibility profile accepts audio/wav or audio/x-wav." if fmt == "WAV" else ""
    return f"Clean {fmt} tested negative; its marked download decoded as {fmt} and recovered {meaning}." + mime_note


def isolated_jobs(client):
    media = fixture("PNG")
    submitted = [(submit(client, media, vector), vector) for vector in SURVEY_VECTORS]
    require(submitted[0][0][0] != submitted[1][0][0], "Separate companion uploads returned the same job ID.")
    for (job_id, path), vector in reversed(submitted):
        marked = download(client, media, job_id, path)
        validate_result("PNG", marked[0], marked[1])
        check_detection(client, marked, True, vector)
    return "Two companion PNG jobs retained distinct IDs and their independent survey payloads."


def malformed(client):
    for route in ("/watermark-jobs", "/detect"):
        expect_project_error(client.request("POST", route), 400, f"{route} without a file")
    valid_status = ("ai_status", "generated")
    valid_tool = ("ai_tools", "openai")
    invalid_fields = (
        ((), "missing survey fields"),
        ((("ai_status", "invalid"), valid_tool), "invalid survey status"),
        ((valid_status, valid_tool, valid_tool), "duplicate tools"),
        ((valid_status, ("ai_status", "edited"), valid_tool), "duplicate status fields"),
        ((valid_status, ("ai_tools", "not-a-tool")), "unknown survey tool"),
    )
    for fields, reason in invalid_fields:
        response = client.request("POST", "/watermark-jobs", fields=fields, file=fixture("PNG"))
        expect_project_error(response, 400, f"Create companion job with {reason}")
    return "Missing files and missing, invalid, or duplicate survey fields returned HTTP 400 with project errors."


def unsupported(client):
    media = image_file("GIF")
    response = client.request("POST", "/watermark-jobs", fields=survey_fields(SURVEY_VECTORS[0]), file=media)
    expect_project_error(response, 415, "Create companion job with GIF")
    expect_project_error(client.request("POST", "/detect", file=media), 415, "Detect companion GIF")
    return "Both companion upload routes rejected GIF with HTTP 415 and a project error."


COMPANION_CASES = (
    ("health", check_health),
    ("roundtrip-png", partial(roundtrip, fmt="PNG")),
    ("roundtrip-jpeg", partial(roundtrip, fmt="JPEG")),
    ("roundtrip-wav", partial(roundtrip, fmt="WAV")),
    ("roundtrip-mp3", partial(roundtrip, fmt="MP3")),
    ("roundtrip-mp4", partial(roundtrip, fmt="MP4")),
    ("independent-jobs", isolated_jobs),
    ("malformed-upload", malformed),
    ("unsupported-media", unsupported),
    ("unknown-job", check_missing_job),
) + build_shared_cases(
    upload_fields=survey_fields(SURVEY_VECTORS[0]),
    submit_png=partial(submit, vector=SURVEY_VECTORS[0]),
    verify_marked_png=partial(check_detection, marked=True, vector=SURVEY_VECTORS[0]),
)
