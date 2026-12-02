package com.magneetar.app

import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * Unit tests for [decideSimFingerprint] — the compare-and-baseline state machine
 * behind permission-free SIM-change detection.
 *
 * The Android glue (TelephonyManager / SharedPreferences) is thin and has no
 * plain-JVM seam; the decisions it makes are all here, so these tests pin the
 * behaviour that must never regress:
 *  - a fresh install silently baselines and never alerts;
 *  - only a changed fingerprint flags, and it never flags twice for one change
 *    (the caller clears the pending bit on consume);
 *  - an empty fingerprint (SIM removed/loading, Wi-Fi-only device) is never a
 *    change signal;
 *  - the documented permission-free blind spot (same-carrier swap) stays
 *    invisible rather than false-alerting.
 */
class SimChangeMonitorTest {

    private val mtn = "62130|MTN"
    private val airtel = "62120|Airtel"

    @Test
    fun `first usable fingerprint baselines and never alerts`() {
        assertEquals(SimFingerprintAction.BASELINE, decideSimFingerprint(mtn, null))
    }

    @Test
    fun `unchanged fingerprint does nothing`() {
        assertEquals(SimFingerprintAction.NONE, decideSimFingerprint(mtn, mtn))
    }

    @Test
    fun `different carrier flags the change`() {
        assertEquals(SimFingerprintAction.FLAG, decideSimFingerprint(airtel, mtn))
    }

    @Test
    fun `empty fingerprint is never a change signal`() {
        assertEquals(SimFingerprintAction.NONE, decideSimFingerprint("", mtn))
    }

    @Test
    fun `empty fingerprint on first run does not baseline`() {
        // Storing "" as the baseline would make the next real SIM look like a
        // swap the moment telephony becomes readable.
        assertEquals(SimFingerprintAction.NONE, decideSimFingerprint("", null))
    }

    @Test
    fun `same-carrier swap is invisible (documented permission-free limit)`() {
        // MCC/MNC and operator name are identical; without READ_PHONE_STATE
        // there is nothing to compare, and a false alert is worse than silence.
        assertEquals(SimFingerprintAction.NONE, decideSimFingerprint("62130|MTN", mtn))
    }

    @Test
    fun `reverting to the previous SIM flags again`() {
        // After a flagged swap the baseline is the new SIM, so swapping back is
        // a fresh, reportable change.
        assertEquals(SimFingerprintAction.FLAG, decideSimFingerprint(mtn, airtel))
    }
}
