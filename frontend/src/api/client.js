import axios from 'axios';

const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000/api/v1/';

const client = axios.create({
  baseURL: API_URL,
  headers: {
    'Content-Type': 'application/json',
  },
});

// Request Interceptor: Attach access token
client.interceptors.request.use(
  (config) => {
    const token = localStorage.getItem('access_token');
    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }
    return config;
  },
  (error) => {
    return Promise.reject(error);
  }
);

let refreshPromise = null;

const clearAuthAndNotify = () => {
  localStorage.removeItem('access_token');
  localStorage.removeItem('refresh_token');
  window.dispatchEvent(new Event('auth-logout'));
};

const isJwtLike = (token) => {
  if (typeof token !== 'string') return false;
  const trimmed = token.trim();
  if (!trimmed) return false;
  const parts = trimmed.split('.');
  return parts.length === 3 && parts.every((p) => p.length > 0);
};

// Response Interceptor: Handle token refresh on 401 Unauthorized
client.interceptors.response.use(
  (response) => response,
  async (error) => {
    const originalRequest = error.config || {};
    const reqUrl = String(originalRequest.url || '');

    // Never attempt token refresh on login or refresh endpoint failures
    if (reqUrl.includes('auth/login')) {
      return Promise.reject(error);
    }

    // Check if error status is 401 and not already retried
    if (error.response && error.response.status === 401 && !originalRequest._retry) {
      originalRequest._retry = true;
      const refreshToken = localStorage.getItem('refresh_token');

      if (!isJwtLike(refreshToken)) {
        clearAuthAndNotify();
        return Promise.reject(error);
      }

      try {
        // Reuse a single in-flight refresh promise across concurrent 401 responses
        if (!refreshPromise) {
          refreshPromise = axios
            .post(`${API_URL}auth/login/refresh/`, { refresh: refreshToken })
            .then((res) => {
              const payload = res.data?.data || {};
              const access = payload.access;
              const rotatedRefresh = payload.refresh;
              if (!access) {
                throw new Error('Missing access token in refresh response');
              }
              localStorage.setItem('access_token', access);
              if (rotatedRefresh) {
                localStorage.setItem('refresh_token', rotatedRefresh);
              }
              return access;
            })
            .finally(() => {
              refreshPromise = null;
            });
        }

        const newAccess = await refreshPromise;
        originalRequest.headers = originalRequest.headers || {};
        originalRequest.headers.Authorization = `Bearer ${newAccess}`;
        return client(originalRequest);
      } catch (refreshError) {
        console.error('Refresh token expired or invalid:', refreshError);
        clearAuthAndNotify();
      }
    }

    return Promise.reject(error);
  }
);

export default client;
