import AsyncStorage from "@react-native-async-storage/async-storage";
import { AuthSession, UserProfile } from "../types/video";

const AUTH_TOKEN_KEY = "@polyglot_jwt_token";
const AUTH_USER_KEY = "@polyglot_auth_user";

export async function getSavedAuthSession(): Promise<AuthSession | null> {
  try {
    const [token, rawUser] = await Promise.all([
      AsyncStorage.getItem(AUTH_TOKEN_KEY),
      AsyncStorage.getItem(AUTH_USER_KEY),
    ]);
    if (!token || !rawUser) return null;
    const user: UserProfile = JSON.parse(rawUser);
    return { access_token: token, user };
  } catch {
    return null;
  }
}

export async function saveAuthSession(session: AuthSession): Promise<void> {
  try {
    await Promise.all([
      AsyncStorage.setItem(AUTH_TOKEN_KEY, session.access_token),
      AsyncStorage.setItem(AUTH_USER_KEY, JSON.stringify(session.user)),
    ]);
  } catch {
    // Non-fatal storage error
  }
}

export async function clearAuthSession(): Promise<void> {
  try {
    await Promise.all([
      AsyncStorage.removeItem(AUTH_TOKEN_KEY),
      AsyncStorage.removeItem(AUTH_USER_KEY),
    ]);
  } catch {
    // Non-fatal storage error
  }
}
