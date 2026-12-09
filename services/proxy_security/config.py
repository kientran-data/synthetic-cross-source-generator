import os
from dataclasses import dataclass
from urllib.parse import urlsplit


def read_token(name: str) -> str:
    value = os.getenv(name, "")

    if (
        len(value) < 16
        or not value.isascii()
        or any(
            c.isspace() or not c.isprintable()
            for c in value
        )
    ):
        raise RuntimeError(
            f"Configure {name} with at least "
            "16 printable ASCII characters, "
            "without whitespace"
        )

    return value


@dataclass(frozen=True, repr=False)
class Settings:
    inbound_token: str
    outbound_token: str
    downstream_url: str

    timeout_seconds: float = 7.0
    max_body_bytes: int = 4 * 1024 * 1024

    @classmethod
    def from_env(cls):
        inbound = read_token("PROXY_INBOUND_TOKEN")
        outbound = read_token("PROXY_OUTBOUND_TOKEN")

        if inbound == outbound:
            raise RuntimeError(
                "Proxy inbound and outbound tokens must differ"
            )

        url = os.getenv("PROXY_DOWNSTREAM_URL", "")
        parsed = urlsplit(url)

        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or parsed.path != "/api/camera/events"
        ):
            raise RuntimeError(
                "Configure PROXY_DOWNSTREAM_URL "
                "as a fixed HTTP(S) camera events URL"
            )

        _ = parsed.port

        return cls(inbound, outbound, url)