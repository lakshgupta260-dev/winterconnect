import React, { createContext, useContext, useEffect, useState } from "react";
import {
  AuthUser,
  confirmCognitoSignUp,
  isCognitoConfigured,
  isLocalDevMode,
  refreshCognitoSession,
  resendCognitoSignUpCode,
  restoreCognitoSession,
  signInLocalDev,
  signInWithCognito,
  signOutCognito,
  signUpWithCognito,
} from "../services/auth";
import { api } from "../services/api";
import type { UserRole } from "../types/api";

export type RegistrationOutcome =
  | { status: "ACTIVE"; user: AuthUser }
  | { status: "PENDING_APPROVAL"; message: string };

interface AuthContextValue {
  user: AuthUser | null;
  loading: boolean;
  cognitoConfigured: boolean;
  localDevMode: boolean;
  login: (email: string, password: string, expectedRole?: UserRole) => Promise<AuthUser>;
  registerStart: (params: {
    email: string;
    password: string;
    name: string;
    ngoId: string;
  }) => Promise<{ userConfirmed: boolean; destination?: string }>;
  registerConfirmAndFinish: (params: {
    email: string;
    password: string;
    code?: string;
    name: string;
    ngoId: string;
    role: "volunteer" | "coordinator";
  }) => Promise<RegistrationOutcome>;
  resendRegisterCode: (email: string) => Promise<void>;
  loginLocalDemo: (email: string, expectedRole?: UserRole) => Promise<AuthUser>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    restoreCognitoSession()
      .then(async (restored) => {
        if (!restored) {
          setUser(null);
          return;
        }
        try {
          const profile = await api.getMyAuthProfile(restored.idToken);
          setUser({
            ...restored,
            role: profile.role,
            ngoId: profile.ngo_id,
          });
        } catch {
          signOutCognito();
          setUser(null);
        }
      })
      .finally(() => setLoading(false));
  }, []);

  async function login(email: string, password: string, expectedRole?: UserRole): Promise<AuthUser> {
    const session = await signInWithCognito(email, password);
    try {
      const profile = await api.getMyAuthProfile(session.idToken);
      if (expectedRole && profile.role !== expectedRole) {
        throw new Error(
          `Role mismatch: this account belongs to '${profile.role}', not '${expectedRole}'.`
        );
      }
      const verifiedUser: AuthUser = {
        ...session,
        role: profile.role,
        ngoId: profile.ngo_id,
      };
      setUser(verifiedUser);
      return verifiedUser;
    } catch (err) {
      signOutCognito();
      setUser(null);
      throw err instanceof Error ? err : new Error("Authorization failed.");
    }
  }

  async function loginLocalDemo(email: string, expectedRole?: UserRole): Promise<AuthUser> {
    const loggedIn = await signInLocalDev(email);
    if (expectedRole && loggedIn.role !== expectedRole) {
      throw new Error(
        `Role mismatch: this account belongs to '${loggedIn.role}', not '${expectedRole}'.`
      );
    }
    setUser(loggedIn);
    return loggedIn;
  }

  async function registerStart(params: {
    email: string;
    password: string;
    name: string;
    ngoId: string;
  }) {
    return signUpWithCognito(params);
  }

  async function registerConfirmAndFinish(params: {
    email: string;
    password: string;
    code?: string;
    name: string;
    ngoId: string;
    role: "volunteer" | "coordinator";
  }): Promise<RegistrationOutcome> {
    if (params.code && params.code.trim()) {
      await confirmCognitoSignUp(params.email, params.code);
    }
    const initialSession = await signInWithCognito(params.email, params.password);
    try {
      const profile = await api.completeSelfRegistrationProfile(initialSession.idToken, {
        role: params.role,
        ngo_id: params.ngoId,
        name: params.name,
      });

      if (params.role === "coordinator" || profile.approval_status === "PENDING_APPROVAL") {
        // Pending coordinator MUST NOT receive a session or dashboard access until Admin approves
        signOutCognito();
        setUser(null);
        return {
          status: "PENDING_APPROVAL",
          message:
            profile.message || "Your coordinator registration is awaiting Admin approval.",
        };
      }

      const refreshed = (await refreshCognitoSession()) || initialSession;
      const verified = await api.getMyAuthProfile(refreshed.idToken);
      const activeUser: AuthUser = {
        ...refreshed,
        role: verified.role,
        ngoId: verified.ngo_id,
      };
      setUser(activeUser);
      return { status: "ACTIVE", user: activeUser };
    } catch (err) {
      signOutCognito();
      setUser(null);
      throw err instanceof Error ? err : new Error("Profile completion failed.");
    }
  }

  async function resendRegisterCode(email: string): Promise<void> {
    return resendCognitoSignUpCode(email);
  }

  function logout(): void {
    signOutCognito();
    setUser(null);
  }

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        cognitoConfigured: isCognitoConfigured(),
        localDevMode: isLocalDevMode(),
        login,
        registerStart,
        registerConfirmAndFinish,
        resendRegisterCode,
        loginLocalDemo,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}
