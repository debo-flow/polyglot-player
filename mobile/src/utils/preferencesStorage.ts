import AsyncStorage from "@react-native-async-storage/async-storage";
import { AudioSelection, CaptionSelection } from "../types/video";

const CAPTION_PREF_KEY = "@polyglot_preferred_caption_lang";
const AUDIO_PREF_KEY = "@polyglot_preferred_audio_lang";

const VALID_CAPTIONS: CaptionSelection[] = ["off", "hi", "bn", "en"];
const VALID_AUDIOS: AudioSelection[] = ["original", "hi", "bn", "en"];

export async function getSavedCaptionPreference(): Promise<CaptionSelection | null> {
  try {
    const val = await AsyncStorage.getItem(CAPTION_PREF_KEY);
    if (val && VALID_CAPTIONS.includes(val as CaptionSelection)) {
      return val as CaptionSelection;
    }
    return null;
  } catch {
    return null;
  }
}

export async function saveCaptionPreference(
  selection: CaptionSelection
): Promise<void> {
  try {
    await AsyncStorage.setItem(CAPTION_PREF_KEY, selection);
  } catch {
    // Ignore storage errors
  }
}

export async function getSavedAudioPreference(): Promise<AudioSelection | null> {
  try {
    const val = await AsyncStorage.getItem(AUDIO_PREF_KEY);
    if (val && VALID_AUDIOS.includes(val as AudioSelection)) {
      return val as AudioSelection;
    }
    return null;
  } catch {
    return null;
  }
}

export async function saveAudioPreference(
  selection: AudioSelection
): Promise<void> {
  try {
    await AsyncStorage.setItem(AUDIO_PREF_KEY, selection);
  } catch {
    // Ignore storage errors
  }
}
