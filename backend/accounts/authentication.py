from rest_framework.exceptions import PermissionDenied
from rest_framework_simplejwt.authentication import JWTAuthentication

# Only these stay usable while a temporary password is still in place.
ALLOWED_PATHS = ('/api/auth/me/', '/api/auth/change-password/')


class PasswordChangeJWTAuthentication(JWTAuthentication):
    def authenticate(self, request):
        result = super().authenticate(request)
        if result and result[0].must_change_password and request.path_info not in ALLOWED_PATHS:
            raise PermissionDenied({'detail': 'Change your password to continue.', 'code': 'password_change_required'})
        return result
