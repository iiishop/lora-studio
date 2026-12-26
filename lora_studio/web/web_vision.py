"""Runtime-only endpoint credentials and lossless Web vision transport."""

import base64
from importlib.util import find_spec
from io import BytesIO
from typing import Literal
from urllib.parse import urlsplit

import requests
from fastapi import HTTPException
from pydantic import Field

from lora_studio.core import captions
from lora_studio.web.workbench import VisionEndpointConfig


class Endpoint(VisionEndpointConfig):
    concurrency: int = Field(default=1, strict=True, ge=1, le=8)

    def checked(self):
        if self.backend == "openai":
            try:
                url = urlsplit(self.base_url)
                _ = url.port
                if (
                    not url.hostname
                    or any(c in self.base_url for c in "@?#\\")
                    or any(c.isspace() or ord(c) < 32 for c in self.base_url)
                ):
                    raise ValueError
            except ValueError:
                raise HTTPException(422, "invalid_endpoint") from None
        return self


class Form(Endpoint):
    key_action: Literal["keep", "replace", "clear"] = "keep"

    def resolve(self, old):
        self.checked()
        key = self.api_key.get_secret_value() if self.api_key else ""
        if self.key_action == "replace":
            if not key or not key.isascii() or not key.isprintable() or " " in key:
                raise HTTPException(422, "invalid_endpoint")
        elif key:
            raise HTTPException(422, "invalid_endpoint")
        elif self.key_action == "keep" and old and old.base_url == self.base_url:
            key = old.api_key
        return Endpoint(**self.model_dump(exclude={"key_action"}), api_key=key or None)


def blip_available():
    return (
        captions.BLIP.is_file()
        and (captions.ROOT / "models/blip/vocab.txt").is_file()
        and all(find_spec(name) for name in ("torch", "transformers"))
    )


class VisionError(Exception):
    """Only stable error codes cross the API."""


def generate(endpoint, image, messages):
    if endpoint.backend == "blip":
        try:
            return captions.local(image)
        except (
            ImportError,
            OSError,
            RuntimeError,
            ValueError,
            KeyError,
            AssertionError,
            TypeError,
            AttributeError,
        ):
            raise VisionError("unavailable") from None
    buf = BytesIO()
    image.info.clear()
    image.save(buf, "PNG")
    url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    content = [
        {"type": "text", "text": messages[-1]["content"]},
        {"type": "image_url", "image_url": {"url": url}},
    ]
    body = {
        "model": endpoint.model,
        "messages": messages[:-1] + [{"role": "user", "content": content}],
    }
    key = endpoint.api_key.get_secret_value() if endpoint.api_key else ""
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.post(
                captions.endpoint(endpoint.base_url),
                json=body,
                headers={"Authorization": "Bearer " + key} if key else {},
                timeout=endpoint.timeout,
                allow_redirects=False,
            )
    except requests.Timeout:
        raise VisionError("timeout") from None
    except (requests.RequestException, ValueError, OverflowError):
        raise VisionError("connection") from None
    code = response.status_code
    if code != 200:
        raise VisionError(
            {401: "auth", 403: "auth", 404: "model"}.get(code, f"http_{code}")
        )
    try:
        choice = response.json()["choices"][0]
        message = choice["message"]
        text = captions.think_free(message["content"])
        if (
            not text
            or (key and key in text)
            or message.get("refusal")
            or choice.get("finish_reason") not in (None, "stop")
            or "\x00" in text
        ):
            raise ValueError
        captions.reject_decline(text)
        return text
    except (IndexError, TypeError, ValueError, KeyError, AttributeError):
        raise VisionError("invalid_response") from None
