from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

import jwt
from jwt import PyJWKClient
from jwt.exceptions import InvalidTokenError, PyJWKClientError

from app.core.config import Settings
from app.core.errors import APIError

_ALLOWED_ASYMMETRIC_ALGS = ("RS256", "ES256")


class AuthError(APIError):
    """Authentication failure (401) or missing auth configuration (503)."""

    def __init__(self, message: str, code: str = "invalid_token", status_code: int = 401) -> None:
        headers = {"WWW-Authenticate": "Bearer"} if status_code == 401 else None
        super().__init__(status_code=status_code, code=code, message=message, headers=headers)


@dataclass(frozen=True)
class AuthUser:
    id: UUID
    email: str | None
    role: str | None


class TokenVerifier:
    """Verifies Supabase Auth access tokens.

    Supports both signing setups Supabase offers:
      * legacy shared secret -> HS256
      * asymmetric signing keys -> RS256 / ES256 via JWKS
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._jwks_client: PyJWKClient | None = None

    @property
    def configured(self) -> bool:
        return bool(self._settings.supabase_jwt_secret or self._settings.resolved_jwks_url)

    @property
    def methods(self) -> list[str]:
        methods: list[str] = []
        if self._settings.supabase_jwt_secret:
            methods.append("hs256")
        if self._settings.resolved_jwks_url:
            methods.append("jwks")
        return methods

    def _get_jwks_client(self) -> PyJWKClient:
        if self._jwks_client is None:
            jwks_url = self._settings.resolved_jwks_url
            if not jwks_url:
                raise AuthError("Authentication is not configured.", code="auth_not_configured", status_code=503)
            self._jwks_client = PyJWKClient(jwks_url, cache_keys=True, lifespan=300)
        return self._jwks_client

    def verify(self, token: str) -> AuthUser:
        if not self.configured:
            raise AuthError(
                "Authentication is not configured. Set SUPABASE_URL or SUPABASE_JWT_SECRET.",
                code="auth_not_configured",
                status_code=503,
            )

        try:
            header = jwt.get_unverified_header(token)
        except InvalidTokenError as exc:
            raise AuthError("Invalid access token.") from exc

        alg = header.get("alg")
        if not isinstance(alg, str) or not alg:
            raise AuthError("Invalid access token.")

        decode_kwargs: dict[str, object] = {
            "audience": self._settings.supabase_jwt_audience,
            "options": {"require": ["exp", "sub"]},
        }
        if self._settings.supabase_issuer:
            decode_kwargs["issuer"] = self._settings.supabase_issuer

        try:
            if alg == "HS256":
                if not self._settings.supabase_jwt_secret:
                    raise AuthError("Token signing method is not configured.", code="auth_not_configured", status_code=503)
                claims = jwt.decode(
                    token,
                    self._settings.supabase_jwt_secret,
                    algorithms=["HS256"],
                    **decode_kwargs,
                )
            elif alg in _ALLOWED_ASYMMETRIC_ALGS:
                signing_key = self._get_jwks_client().get_signing_key_from_jwt(token)
                claims = jwt.decode(
                    token,
                    signing_key.key,
                    algorithms=[alg],
                    **decode_kwargs,
                )
            else:
                raise AuthError("Unsupported token signing algorithm.")
        except AuthError:
            raise
        except (InvalidTokenError, PyJWKClientError, ValueError) as exc:
            raise AuthError("Invalid or expired access token.") from exc

        try:
            user_id = UUID(str(claims.get("sub")))
        except (TypeError, ValueError) as exc:
            raise AuthError("Access token has an invalid subject.") from exc

        email = claims.get("email")
        role = claims.get("role")
        return AuthUser(
            id=user_id,
            email=email if isinstance(email, str) else None,
            role=role if isinstance(role, str) else None,
        )
