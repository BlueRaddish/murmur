package io.github.blueraddish.murmurmic;

import android.content.Context;
import android.content.SharedPreferences;
import org.json.JSONException;
import org.json.JSONObject;

/** One complete recording profile. Missing phone preferences inherit this PC's defaults. */
final class Listening {
    static final String CONTINUOUS="continuous_input", VOICE="voice_enter_enabled", PHRASE="voice_enter_phrase";
    static final Listening DEFAULT=new Listening(false,false,"green radish");
    final boolean continuous, voice;
    final String phrase;

    Listening(boolean continuous,boolean voice,String phrase) {
        this.continuous=continuous;
        this.voice=voice;
        this.phrase=phrase;
    }

    static String normalize(String value) {
        return value.replaceAll("[\\p{Z}\\s\\u0085]+"," ").trim();
    }

    static boolean valid(String phrase) {
        return phrase.codePointCount(0,phrase.length())<=80 && phrase.codePoints().anyMatch(Character::isLetterOrDigit);
    }

    static Listening parse(JSONObject values) {
        if(values==null || !(values.opt(CONTINUOUS) instanceof Boolean) ||
                !(values.opt(VOICE) instanceof Boolean) || !(values.opt(PHRASE) instanceof String)) return null;
        String phrase=normalize(values.optString(PHRASE));
        if(!valid(phrase)) return null;
        return new Listening(values.optBoolean(CONTINUOUS),values.optBoolean(VOICE),phrase);
    }

    JSONObject json() throws JSONException {
        return new JSONObject().put(CONTINUOUS,continuous).put(VOICE,voice).put(PHRASE,phrase);
    }

    static SharedPreferences preferences(Context context) {
        // Match Activity.getPreferences(), including the Lab application ID suffix.
        String name=MainActivity.class.getName(), prefix=context.getPackageName()+".";
        return context.getSharedPreferences(name.startsWith(prefix)?name.substring(prefix.length()):name,Context.MODE_PRIVATE);
    }

    Listening withOverrides(SharedPreferences prefs) {
        boolean mode=prefs.getBoolean("continuous",continuous);
        if(!prefs.contains(VOICE) && !prefs.contains(PHRASE)) return new Listening(mode,voice,phrase);
        // A partially written profile must never arm an inherited command.
        String saved=normalize(prefs.getString(PHRASE,""));
        boolean valid=valid(saved);
        return new Listening(mode,valid && prefs.getBoolean(VOICE,false),valid?saved:DEFAULT.phrase);
    }

    void save(SharedPreferences prefs) {
        if(!valid(phrase)) throw new IllegalArgumentException("Invalid Voice Enter phrase");
        prefs.edit().putBoolean("continuous",continuous).putBoolean(VOICE,voice).putString(PHRASE,phrase).apply();
    }
}
