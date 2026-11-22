"""Five HTTP checks shared by the text and companion protocol profiles."""

from functools import partial
from io import BytesIO

from PIL import Image

from .checks import (
    check_job_schema, expect_project_error, expect_json, expect_status,
    image_file, job_link, require,
)


def _reject_upload(client, media, upload_fields, description):
    for route in ("/watermark-jobs", "/detect"):
        fields = upload_fields if route == "/watermark-jobs" else ()
        response = client.request("POST", route, file=media, fields=fields)
        expect_project_error(response, 400, f"{route} with {description}")
    return f"Both upload routes rejected {description} with HTTP 400 and a project error."


def empty_upload(client, *, upload_fields):
    return _reject_upload(client, ("empty.png", b"", "image/png"), upload_fields, "an empty PNG file")


def corrupt_image(client, *, upload_fields):
    filename, contents, mime = image_file("PNG")
    return _reject_upload(client, (filename, contents[:24], mime), upload_fields,
                          "a truncated PNG file")


def multiple_files(client, *, upload_fields):
    files = (image_file("PNG"), image_file("JPEG"))
    for route in ("/watermark-jobs", "/detect"):
        fields = upload_fields if route == "/watermark-jobs" else ()
        response = client.request("POST", route, files=files, fields=fields)
        expect_project_error(response, 400, f"{route} with two files")
    return "Both upload routes rejected two file parts with HTTP 400 and a project error."


def mismatched_image_format(client, *, upload_fields):
    _filename, jpeg, _mime = image_file("JPEG")
    return _reject_upload(client, ("mismatch.png", jpeg, "image/png"), upload_fields,
                          "JPEG contents named as a PNG file")


def repeatable_download(client, *, submit_png, verify_marked_png):
    media = image_file("PNG")
    job_id, path = submit_png(client, media)
    while True:
        job = expect_json(client.request("GET", path), 200, "Poll repeatable-download job")
        check_job_schema(job, "Poll repeatable-download job", "image")
        require(job["id"] == job_id, "Repeated download polling returned another job ID.")
        if job["status"] == "completed":
            break
        client.pause(0.1)
    result_path = job_link(client, job["resultUrl"], path + "/result", "Repeatable-download job")
    first = client.request("GET", result_path)
    second = client.request("GET", result_path)
    for number, response in enumerate((first, second), 1):
        expect_status(response, 200, f"Download {number}")
        mime = response.headers.get("Content-Type", "").partition(";")[0].strip().lower()
        require(mime == "image/png", f"Download {number} did not return image/png.")
    require(bool(first.body), "The completed job returned an empty result.")
    require(first.body == second.body, "Repeated GET downloads returned different bytes for one completed job.")
    require(first.body != media[1], "The result is unchanged from the clean original PNG.")
    try:
        with Image.open(BytesIO(second.body)) as image:
            require(image.format == "PNG", "Repeated result is not a PNG image.")
            image.load()
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise AssertionError("Repeated result is not a decodable PNG image.") from exc
    verify_marked_png(client, (media[0], second.body, "image/png"))
    return "Two GET downloads of one completed PNG job returned identical decodable bytes and the expected watermark."


def build_shared_cases(*, upload_fields, submit_png, verify_marked_png):
    """Supply each profile's valid insertion fields and watermark assertion."""
    fields = tuple(upload_fields)
    return (
        ("empty-upload", partial(empty_upload, upload_fields=fields)),
        ("corrupt-image", partial(corrupt_image, upload_fields=fields)),
        ("multiple-files", partial(multiple_files, upload_fields=fields)),
        ("mismatched-image-format", partial(mismatched_image_format, upload_fields=fields)),
        ("repeatable-download", partial(repeatable_download, submit_png=submit_png,
                                        verify_marked_png=verify_marked_png)),
    )
