const KEYCLOAK_AUTH_PATH = '/auth/realms/data-platform/protocol/openid-connect/auth';
const CLIENT_ID = 'alpha-web';
export const CHANGE_PASSWORD_PATH = '/profile/account/change-password';

export function buildUpdatePasswordUrl(origin: string): string {
  const params = new URLSearchParams({
    client_id: CLIENT_ID,
    response_type: 'code',
    scope: 'openid',
    redirect_uri: `${origin}${CHANGE_PASSWORD_PATH}`,
    kc_action: 'UPDATE_PASSWORD',
  });
  return `${origin}${KEYCLOAK_AUTH_PATH}?${params.toString()}`;
}
