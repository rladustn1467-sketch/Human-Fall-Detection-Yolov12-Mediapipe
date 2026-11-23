package com.humanfall.app.location;

/**
 * Where positions come from. Kept separate so the Android built-in LocationManager (PlatformLocationSource, used
 * now: no extra library) can later be swapped for Google's Fused Location Provider without touching the service.
 */
public interface LocationSource {
    interface Listener {
        /** A new position. elapsedMs = how long ago it was measured (0 = just now). */
        void onFix(double lat, double lng, Float accuracyM, long elapsedMs);

        /** Location (GPS) on the phone was turned on or off. */
        void onLocationEnabled(boolean enabled);
    }

    /**
     * Start delivering positions about every intervalMs (not more often) on the calling thread's looper. Needs the
     * location permission. powerSaving: measure with power-saving accuracy (staying in one place) instead of full
     * accuracy (moving). giveRecent: also hand over at once a position the phone measured in the last 2 minutes
     * (when sharing starts or resumes, so the family sees a position right away).
     */
    void start(Listener listener, long intervalMs, boolean powerSaving, boolean giveRecent);

    void stop();

    /** Location (GPS) is turned on in the phone's settings. */
    boolean locationEnabled();
}
