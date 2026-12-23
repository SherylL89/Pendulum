export const SESSION = "pendulum.jwt";

export function expiresAt(token: string) {
  try {
    const payload = token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
    const { exp } = JSON.parse(atob(payload));
    return Number.isFinite(exp) ? exp * 1000 : 0;
  } catch {
    return 0;
  }
}

export function logout() {
  localStorage.removeItem(SESSION);
  window.location.replace("/login");
}
