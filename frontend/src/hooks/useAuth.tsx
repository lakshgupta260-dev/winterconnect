import React, { createContext, useContext, useEffect, useState } from "react";
import {
  AuthUser,
  isCognitoConfigured,
  restoreCognitoSession,
  signInWithCognito,
  signOutCognito,
} from "../services/auth";

interface AuthContextValue {
  user: AuthUser | null;
  loading: boolean;
  cognitoConfigured: boolean;
  login: (email: string, password: string) => Promise<AuthUser>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    restoreCognitoSession()
      .then((restored) => setUser(restored))
      .finally(() => setLoading(false));
  }, []);

  async function login(email: string, password: string): Promise<AuthUser> {
    const loggedIn = await signInWithCognito(email, password);
    setUser(loggedIn);
    return loggedIn;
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
        login,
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
