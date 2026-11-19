/**
 * Nigerian phone helpers, shared by every field that collects one.
 *
 * The stripping expression lived inline in two capture forms before this, which is
 * one short of the number that guarantees they drift. Both the pattern and the
 * cap belong in one place, and that place mirrors `common/validators.py` —
 * `NG_PHONE_PATTERN` there is the authority, and this is a copy kept honest by
 * the tests either side of it.
 */

/** Mirrors `common.validators.NG_PHONE_PATTERN`. */
export const NG_PHONE = /^0[789][01]\d{8}$/;

/** An NG mobile number is exactly eleven digits. */
export const NG_PHONE_LENGTH = 11;

/**
 * Keep the digits, drop everything else, stop at eleven.
 *
 * Applied to the whole value on every change rather than to keystrokes, because
 * the input that matters most is a **paste**: a number copied out of a chat app
 * arrives as "+234 801-234-5678", and a handler that only watches typing lets
 * all of that through.
 *
 * Callers keep `type="text"`. `type="number"` drops a leading zero in some
 * browsers and offers a spinner and an exponent, and every Nigerian mobile
 * number begins with 0 — so that control cannot be trusted with the first
 * character of any value this ever holds.
 */
export const toPhoneDigits = (value: string, max: number = NG_PHONE_LENGTH): string => value.replace(/\D/g, "").slice(0, max);

/** Is this a complete, valid NG mobile number? The server re-checks regardless. */
export const isNgPhone = (value: string): boolean => NG_PHONE.test(value);
