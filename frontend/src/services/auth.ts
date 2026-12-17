import {
  AuthenticationDetails,
  CognitoUser,
  CognitoUserAttribute,
  CognitoUserPool,
  CognitoUserSession,
} from "amazon-cognito-identity-js";
import type { UserRole } from "../types/api";

export interface AuthUser {
  userId: string;
  email: string;
  role: UserRole;
  ngoId?: string;
  idToken: string;
}

const POOL_ID = import.meta.env.VITE_COGNITO_USER_POOL_ID || "";
const CLIENT_ID = import.meta.env.VITE_COGNITO_CLIENT_ID || "";
const API_BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/+$/, "");
const LOCAL_DEV = import.meta.env.VITE_LOCAL_DEV === "true";

export function isLocalDevMode(): boolean {
  return LOCAL_DEV && !isCognitoConfigured();
}

export function isCognitoConfigured(): boolean {
  return Boolean(POOL_ID && CLIENT_ID);
}

function getUserPool(): CognitoUserPool {
  if (!isCognitoConfigured()) {
    throw new Error("Cognito environment variables (VITE_COGNITO_USER_POOL_ID, VITE_COGNITO_CLIENT_ID) are not configured.");
  }
  return new CognitoUserPool({ UserPoolId: POOL_ID, ClientId: CLIENT_ID });
}

function decodeJwtPayload(token: string): Record<string, unknown> {
  const parts = token.split(".");
  if (parts.length !== 3) {
    throw new Error("Invalid JWT token.");
  }
  const base64 = parts[1].replace(/-/g, "+").replace(/_/g, "/");
  const jsonStr = decodeURIComponent(
    atob(base64)
      .split("")
      .map((c) => "%" + ("00" + c.charCodeAt(0).toString(16)).slice(-2))
      .join("")
  );
  return JSON.parse(jsonStr);
}

function sessionToAuthUser(session: CognitoUserSession): AuthUser {
  const idToken = session.getIdToken().getJwtToken();
  const payload = decodeJwtPayload(idToken);
  const groups = (payload["cognito:groups"] as string[] | undefined) || [];
  const role = (["admin", "coordinator", "volunteer"].find((r) => groups.includes(r)) || "volunteer") as UserRole;
  return {
    userId: String(payload.sub || ""),
    email: String(payload.email || ""),
    role,
    ngoId: payload["custom:ngo_id"] ? String(payload["custom:ngo_id"]) : undefined,
    idToken,
  };
}

export async function signInLocalDev(email: string): Promise<AuthUser> {
  if (!isLocalDevMode() || !API_BASE) {
    throw new Error("Local dev auth is disabled.");
  }
  const res = await fetch(`${API_BASE}/local-auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email }),
  });
  const data = await res.json();
  if (!res.ok) {
    throw new Error(data?.error?.message || "Local demo login failed.");
  }
  return data as AuthUser;
}

export function signInWithCognito(email: string, password: string): Promise<AuthUser> {
  const pool = getUserPool();
  const user = new CognitoUser({ Username: email.trim().toLowerCase(), Pool: pool });
  const authDetails = new AuthenticationDetails({
    Username: email.trim().toLowerCase(),
    Password: password,
  });

  return new Promise((resolve, reject) => {
    user.authenticateUser(authDetails, {
      onSuccess: (session) => resolve(sessionToAuthUser(session)),
      onFailure: (err) => reject(new Error(err?.message || "Authentication failed")),
      newPasswordRequired: () =>
        reject(new Error("Temporary password must be changed before signing in.")),
    });
  });
}

export function restoreCognitoSession(): Promise<AuthUser | null> {
  if (!isCognitoConfigured()) {
    return Promise.resolve(null);
  }
  const pool = getUserPool();
  const currentUser = pool.getCurrentUser();
  if (!currentUser) {
    return Promise.resolve(null);
  }
  return new Promise((resolve) => {
    currentUser.getSession((err: Error | null, session: CognitoUserSession | null) => {
      if (err || !session || !session.isValid()) {
        resolve(null);
        return;
      }
      resolve(sessionToAuthUser(session));
    });
  });
}

export function signOutCognito(): void {
  if (!isCognitoConfigured()) return;
  getUserPool().getCurrentUser()?.signOut();
}

export function signUpWithCognito(params: {
  email: string;
  password: string;
  name: string;
  ngoId: string;
}): Promise<{ userConfirmed: boolean; destination?: string }> {
  const pool = getUserPool();
  const cleanEmail = params.email.trim().toLowerCase();
  const attrs = [
    new CognitoUserAttribute({ Name: "email", Value: cleanEmail }),
    new CognitoUserAttribute({ Name: "name", Value: params.name.trim() }),
    new CognitoUserAttribute({ Name: "custom:ngo_id", Value: params.ngoId.trim() }),
  ];

  return new Promise((resolve, reject) => {
    pool.signUp(cleanEmail, params.password, attrs, [], (err, result) => {
      if (err) {
        reject(new Error(err.message || "Sign up failed."));
        return;
      }
      resolve({
        userConfirmed: Boolean(result?.userConfirmed),
        destination: result?.codeDeliveryDetails?.Destination,
      });
    });
  });
}

export function confirmCognitoSignUp(email: string, code: string): Promise<void> {
  const pool = getUserPool();
  const user = new CognitoUser({ Username: email.trim().toLowerCase(), Pool: pool });
  return new Promise((resolve, reject) => {
    user.confirmRegistration(code.trim(), true, (err) => {
      if (err) {
        reject(new Error(err.message || "Verification code confirmation failed."));
        return;
      }
      resolve();
    });
  });
}

export function resendCognitoSignUpCode(email: string): Promise<void> {
  const pool = getUserPool();
  const user = new CognitoUser({ Username: email.trim().toLowerCase(), Pool: pool });
  return new Promise((resolve, reject) => {
    user.resendConfirmationCode((err) => {
      if (err) {
        reject(new Error(err.message || "Could not resend verification code."));
        return;
      }
      resolve();
    });
  });
}

export function refreshCognitoSession(): Promise<AuthUser | null> {
  if (!isCognitoConfigured()) {
    return Promise.resolve(null);
  }
  const pool = getUserPool();
  const currentUser = pool.getCurrentUser();
  if (!currentUser) {
    return Promise.resolve(null);
  }
  return new Promise((resolve, reject) => {
    currentUser.getSession((err: Error | null, session: CognitoUserSession | null) => {
      if (err || !session) {
        reject(new Error(err?.message || "No active session."));
        return;
      }
      const refreshToken = session.getRefreshToken();
      currentUser.refreshSession(refreshToken, (refErr: Error | null, newSession: CognitoUserSession) => {
        if (refErr || !newSession) {
          resolve(sessionToAuthUser(session));
          return;
        }
        resolve(sessionToAuthUser(newSession));
      });
    });
  });
}
