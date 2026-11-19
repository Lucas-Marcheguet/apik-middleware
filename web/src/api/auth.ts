/** Endpoints of src/routes/auth.py (prefix /auth). */
import { API_SERVER_URL, http } from './client'
import type { AuthProviders, LoginRequest, LoginResponse, SignupRequest, User } from './types'

export const authApi = {
  login: (body: LoginRequest) => http.post<LoginResponse>('/auth/login', body),
  logout: () => http.post<void>('/auth/logout'),
  signup: (body: SignupRequest) => http.post<User>('/auth/signup', body),
  providers: () => http.get<AuthProviders>('/auth/providers'),
  /** Full-page navigation target: the API redirects the browser to the identity provider. */
  ssoLoginUrl: (providerId: string) =>
    `${API_SERVER_URL}/auth/sso/${encodeURIComponent(providerId)}/login`,
  me: () => http.get<User>('/auth/me'),
}
