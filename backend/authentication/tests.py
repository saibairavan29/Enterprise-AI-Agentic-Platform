from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework.test import APITestCase
from rest_framework import status

User = get_user_model()

class AuthenticationTests(APITestCase):
    """
    Test suite for checking registration, login, token refresh, 
    and profile retrieval/update APIs.
    """
    def setUp(self):
        self.register_url = reverse('auth_register')
        self.login_url = reverse('token_obtain_pair')
        self.profile_url = reverse('user_profile')
        
        # Default test user data
        self.user_data = {
            "username": "testanalyst",
            "email": "analyst@enterprise.ai",
            "password": "securepassword123",
            "password_confirm": "securepassword123",
            "first_name": "Test",
            "last_name": "Analyst",
            "phone_number": "1234567890",
            "role": "analyst"
        }
        
    def test_user_registration(self):
        """
        Verify that new users can self-register with standard parameters.
        """
        response = self.client.post(self.register_url, self.user_data, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['username'], "testanalyst")
        self.assertEqual(response.data['data']['role'], "analyst")

    def test_user_login_and_token_generation(self):
        """
        Verify that valid credentials return JWT access & refresh tokens.
        """
        # Register first
        self.client.post(self.register_url, self.user_data, format='json')
        
        # Login
        login_data = {
            "username": "testanalyst",
            "password": "securepassword123"
        }
        response = self.client.post(self.login_url, login_data, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('access', response.data['data'])
        self.assertIn('refresh', response.data['data'])
        self.assertEqual(response.data['data']['user']['role'], "analyst")

    def test_profile_retrieval_requires_auth(self):
        """
        Verify that unauthenticated requests to profile endpoints are denied.
        """
        response = self.client.get(self.profile_url)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_profile_retrieval_and_update_with_jwt(self):
        """
        Verify that authenticated users can fetch and update profile fields.
        """
        # Register
        self.client.post(self.register_url, self.user_data, format='json')
        
        # Login to obtain access token
        login_data = {
            "username": "testanalyst",
            "password": "securepassword123"
        }
        login_response = self.client.post(self.login_url, login_data, format='json')
        access_token = login_response.data['data']['access']
        
        # Authenticate requests
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {access_token}')
        
        # Get Profile
        profile_response = self.client.get(self.profile_url)
        self.assertEqual(profile_response.status_code, status.HTTP_200_OK)
        self.assertEqual(profile_response.data['data']['username'], "testanalyst")
        
        # Update Profile
        update_data = {
            "first_name": "UpdatedName",
            "phone_number": "0987654321"
        }
        update_response = self.client.put(self.profile_url, update_data, format='json')
        self.assertEqual(update_response.status_code, status.HTTP_200_OK)
        self.assertEqual(update_response.data['data']['first_name'], "UpdatedName")
        self.assertEqual(update_response.data['data']['phone_number'], "0987654321")

    def test_refresh_token_valid_rotation_and_expired_access_restoration(self):
        from datetime import timedelta
        from rest_framework_simplejwt.tokens import RefreshToken
        refresh_url = reverse('token_refresh')
        self.client.post(self.register_url, self.user_data, format='json')
        user = User.objects.get(username="testanalyst")

        # Expired access token fails profile with 401
        refresh = RefreshToken.for_user(user)
        expired_access = refresh.access_token
        expired_access.set_exp(lifetime=timedelta(seconds=-10))
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {str(expired_access)}')
        self.assertEqual(self.client.get(self.profile_url).status_code, status.HTTP_401_UNAUTHORIZED)

        # Valid refresh rotates tokens and restores authenticated profile access
        self.client.credentials()
        ref_resp = self.client.post(refresh_url, {"refresh": str(refresh)}, format='json')
        self.assertEqual(ref_resp.status_code, status.HTTP_200_OK)
        self.assertTrue(ref_resp.data['success'])
        self.assertIn('access', ref_resp.data['data'])
        self.assertIn('refresh', ref_resp.data['data'])

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {ref_resp.data['data']['access']}")
        prof_resp = self.client.get(self.profile_url)
        self.assertEqual(prof_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(prof_resp.data['data']['username'], "testanalyst")

    def test_refresh_token_missing_malformed_expired_and_deleted_user(self):
        from datetime import timedelta
        from rest_framework_simplejwt.tokens import RefreshToken
        refresh_url = reverse('token_refresh')
        self.client.post(self.register_url, self.user_data, format='json')
        user = User.objects.get(username="testanalyst")

        # Missing refresh token -> 400
        r_missing = self.client.post(refresh_url, {}, format='json')
        self.assertEqual(r_missing.status_code, status.HTTP_400_BAD_REQUEST)

        # Malformed refresh token -> 401
        r_malformed = self.client.post(refresh_url, {"refresh": "not.a.jwt"}, format='json')
        self.assertEqual(r_malformed.status_code, status.HTTP_401_UNAUTHORIZED)

        # Expired refresh token -> 401
        exp_refresh = RefreshToken.for_user(user)
        exp_refresh.set_exp(lifetime=timedelta(seconds=-10))
        r_expired = self.client.post(refresh_url, {"refresh": str(exp_refresh)}, format='json')
        self.assertEqual(r_expired.status_code, status.HTTP_401_UNAUTHORIZED)

        # Deleted user refresh token -> 401 (never 500, no internal exception leaked)
        deleted_user_refresh = str(RefreshToken.for_user(user))
        user.delete()
        r_deleted = self.client.post(refresh_url, {"refresh": deleted_user_refresh}, format='json')
        self.assertEqual(r_deleted.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertFalse(r_deleted.data['success'])
        self.assertEqual(r_deleted.data['errors'].get('code'), 'user_not_found')
        self.assertNotIn('DoesNotExist', str(r_deleted.data))
        self.assertNotIn('Traceback', str(r_deleted.data))
