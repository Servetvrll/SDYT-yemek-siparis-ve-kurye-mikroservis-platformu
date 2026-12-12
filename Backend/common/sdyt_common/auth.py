from rest_framework.permissions import BasePermission
from rest_framework_simplejwt.models import TokenUser


class RoleTokenUser(TokenUser):
    """DB sorgusu yapmadan JWT içindeki rol ve e-posta bilgisini okur."""

    @property
    def role(self) -> str | None:
        return self.token.get("role")

    @property
    def email(self) -> str | None:
        return self.token.get("email")


def require_roles(*allowed_roles: str):
    """Belirli rollere izin veren DRF permission üreticisi."""

    class HasRequiredRole(BasePermission):
        message = "Bu işlem için yetkiniz bulunmamaktadır."

        def has_permission(self, request, view) -> bool:
            user = request.user
            if not user or not user.is_authenticated:
                return False
            role = getattr(user, "role", None)
            if role is None and hasattr(user, "token"):
                role = user.token.get("role")
            return role in allowed_roles

    return HasRequiredRole