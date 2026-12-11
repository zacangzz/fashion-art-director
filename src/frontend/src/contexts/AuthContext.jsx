import React, { createContext, useContext, useEffect, useState, useCallback, useRef } from "react";
import {
  onAuthStateChanged,
  signInWithPopup,
  signInWithEmailAndPassword,
  createUserWithEmailAndPassword,
  signOut,
} from "firebase/auth";
import { auth, googleProvider } from "../config/firebase";
import {
  fetchCurrentUserProfile,
  setProxyUserId,
  clearProxyUserId,
  getProxyUserId,
} from "../services/apiClient";

const AuthContext = createContext({
  currentUser: null,
  userProfile: null,
  loading: true,
  isDevBypass: false,
  isProxying: false,
  proxyUser: null,
  signInWithGoogle: async () => {},
  signInWithEmail: async () => {},
  signUpWithEmail: async () => {},
  signOutUser: async () => {},
  quickDevLogin: async () => {},
  refreshUserProfile: async () => {},
  startProxy: async () => {},
  stopProxy: async () => {},
  getIdToken: async () => null,
});

export function AuthProvider({ children }) {
  const [currentUser, setCurrentUser] = useState(null);
  const [userProfile, setUserProfile] = useState(null);
  const [loading, setLoading] = useState(true);
  const [isDevBypass, setIsDevBypass] = useState(() => localStorage.getItem("dev_bypass_auth") === "true");
  const inFlightSyncRef = useRef(null);

  const syncUserProfile = useCallback(async (user, { force = false } = {}) => {
    if (!user && !localStorage.getItem("dev_bypass_auth")) {
      setUserProfile(null);
      return;
    }
    const syncKey = `${user?.uid || "dev"}:${getProxyUserId() || "self"}`;
    if (!force && inFlightSyncRef.current?.key === syncKey) {
      return inFlightSyncRef.current.promise;
    }

    const requestPromise = (async () => {
      try {
        const profile = await fetchCurrentUserProfile();
        setUserProfile(profile);
      } catch (err) {
        console.warn("Failed to fetch user profile:", err);
        if (user) {
          setUserProfile({
            id: user.uid,
            uid: user.uid,
            email: user.email,
            display_name: user.displayName || user.email?.split("@")[0] || "Studio User",
            photo_url: user.photoURL,
            role: "user",
            status: "pending_invite",
            is_approved: false,
            is_admin: false,
            is_proxy: false,
            proxied_by: null,
            real_user: null,
          });
        }
      } finally {
        if (inFlightSyncRef.current?.promise === requestPromise) {
          inFlightSyncRef.current = null;
        }
      }
    })();

    inFlightSyncRef.current = { key: syncKey, promise: requestPromise };
    return requestPromise;
  }, []);

  useEffect(() => {
    if (isDevBypass || localStorage.getItem("dev_bypass_auth") === "true") {
      const devUser = {
        uid: "local_dev_user",
        email: "developer@local.studio",
        displayName: "Local Developer",
        photoURL: null,
      };
      setCurrentUser(devUser);
      if (!isDevBypass) {
        setIsDevBypass(true);
      }
      syncUserProfile(devUser).finally(() => setLoading(false));
      return undefined;
    }

    const unsubscribe = onAuthStateChanged(auth, async (user) => {
      setCurrentUser(user);
      if (user) {
        await syncUserProfile(user);
      } else {
        setUserProfile(null);
      }
      setLoading(false);
    });

    return unsubscribe;
  }, [isDevBypass, syncUserProfile]);

  const signInWithGoogle = async () => {
    clearProxyUserId();
    localStorage.removeItem("dev_bypass_auth");
    setIsDevBypass(false);
    const result = await signInWithPopup(auth, googleProvider);
    setCurrentUser(result.user);
    await syncUserProfile(result.user);
    return result;
  };

  const signInWithEmail = async (email, password) => {
    clearProxyUserId();
    localStorage.removeItem("dev_bypass_auth");
    setIsDevBypass(false);
    const result = await signInWithEmailAndPassword(auth, email, password);
    setCurrentUser(result.user);
    await syncUserProfile(result.user);
    return result;
  };

  const signUpWithEmail = async (email, password) => {
    clearProxyUserId();
    localStorage.removeItem("dev_bypass_auth");
    setIsDevBypass(false);
    const result = await createUserWithEmailAndPassword(auth, email, password);
    setCurrentUser(result.user);
    await syncUserProfile(result.user);
    return result;
  };

  const quickDevLogin = async () => {
    clearProxyUserId();
    localStorage.setItem("dev_bypass_auth", "true");
    setIsDevBypass(true);
    const devUser = {
      uid: "local_dev_user",
      email: "developer@local.studio",
      displayName: "Local Developer",
      photoURL: null,
    };
    setCurrentUser(devUser);
    await syncUserProfile(devUser);
    setLoading(false);
  };

  const signOutUser = async () => {
    clearProxyUserId();
    localStorage.removeItem("dev_bypass_auth");
    setIsDevBypass(false);
    try {
      if (auth.currentUser) {
        await signOut(auth);
      }
    } catch (err) {
      console.warn("Sign out error:", err);
    }
    setCurrentUser(null);
    setUserProfile(null);
  };

  const startProxy = async (targetUser) => {
    if (!targetUser) return;
    const targetId = targetUser.id || targetUser.uid || targetUser.email;
    setProxyUserId(targetId);
    await syncUserProfile(currentUser, { force: true });
  };

  const stopProxy = async () => {
    clearProxyUserId();
    await syncUserProfile(currentUser, { force: true });
  };

  const refreshUserProfile = async () => {
    await syncUserProfile(currentUser, { force: true });
  };

  const getIdToken = async () => {
    if (isDevBypass) return "local_dev_token";
    if (!currentUser) return null;
    return currentUser.getIdToken ? currentUser.getIdToken() : "local_dev_token";
  };

  const isProxying = Boolean(userProfile?.is_proxy);
  const proxyUser = isProxying ? userProfile : null;

  const value = {
    currentUser,
    userProfile,
    loading,
    isDevBypass,
    isProxying,
    proxyUser,
    signInWithGoogle,
    signInWithEmail,
    signUpWithEmail,
    signOutUser,
    quickDevLogin,
    refreshUserProfile,
    startProxy,
    stopProxy,
    getIdToken,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  return useContext(AuthContext);
}
