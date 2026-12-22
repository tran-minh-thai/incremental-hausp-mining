// SPDX-License-Identifier: MIT
import java.math.BigDecimal;
import java.math.BigInteger;

/**
 * Exact threshold tests.
 *
 * <p>The threshold ratio minUtil is read as a fraction p/q from its decimal digits ({@code Double.toString}, which
 * gives the shortest decimal that reads back as the same double, so 0.07 becomes 7/100). A quantity u of a pattern of
 * length len meets the threshold when u &gt;= minUtil * len * totalU, tested in integers as q * u &gt;= p * len * totalU.
 * Every quantity tested (utility, SWU, the upper bounds) is an integer, so the test is the same as u &gt;= need(len),
 * where need(len) is the smallest integer that meets it: ceil(p * len * totalU / q).
 *
 * <p>Computed in floating point, minUtil * totalU * len can round above an integer that meets the threshold
 * (0.07 * 100 = 7.000000000000001), and the pattern of that utility is then lost. need(len) is computed in long
 * arithmetic with overflow checks, falling back to BigInteger. p and q are kept as BigInteger as well: a threshold
 * written with 16 significant digits, such as 9.702014156824094E-5, has q = 10^20, beyond the long range.
 */
public final class ExactThreshold {
    private final BigInteger pB, qB;    // minUtil = p / q, q > 0
    private final long p, q;            // the same in long when both fit, else 0 (the BigInteger path is used)
    private final boolean small;
    private final long totalU;
    private long[] cache = new long[64];
    private int cached = 0;              // need(len) is cached for 1 <= len < cached

    public ExactThreshold(double minUtil, long totalU) {
        if (!(minUtil > 0)) throw new IllegalArgumentException("minUtil must be positive: " + minUtil);
        BigDecimal d = new BigDecimal(Double.toString(minUtil)).stripTrailingZeros();
        BigInteger num = d.unscaledValue();
        BigInteger den = BigInteger.ONE;
        if (d.scale() > 0) den = BigInteger.TEN.pow(d.scale());
        else num = num.multiply(BigInteger.TEN.pow(-d.scale()));
        BigInteger g = num.gcd(den);
        this.pB = num.divide(g);
        this.qB = den.divide(g);
        this.small = pB.bitLength() < 63 && qB.bitLength() < 63;
        this.p = small ? pB.longValue() : 0;
        this.q = small ? qB.longValue() : 0;
        this.totalU = totalU;
    }

    public BigInteger numerator() { return pB; }
    public BigInteger denominator() { return qB; }
    public long totalUtility() { return totalU; }

    /** The smallest integer u with q * u &gt;= p * len * totalU (len &gt;= 0). */
    public long need(long len) {
        if (len < cached) return cache[(int) len];
        long v = compute(len);
        if (len < 4096) {
            if (len >= cache.length) cache = java.util.Arrays.copyOf(cache, (int) Math.max(len + 1, 2L * cache.length));
            for (long l = cached; l < len; l++) cache[(int) l] = compute(l);
            cache[(int) len] = v;
            cached = (int) len + 1;
        }
        return v;
    }

    /** need(len) as a double; exact while need(len) &lt; 2^53, which this checks. */
    public double needD(long len) {
        long v = need(len);
        if (Math.abs(v) > (1L << 53)) throw new ArithmeticException("threshold " + v + " is not exact as a double");
        return v;
    }

    /** True when the integer quantity u meets the threshold for a pattern of length len. */
    public boolean meets(long u, long len) { return u >= need(len); }

    private long compute(long len) {
        if (small) {
            try {
                long r = Math.multiplyExact(Math.multiplyExact(p, len), totalU);
                return Math.floorDiv(r, q) + (Math.floorMod(r, q) == 0 ? 0 : 1);
            } catch (ArithmeticException overflow) {
                // fall through to BigInteger
            }
        }
        {
            BigInteger r = pB.multiply(BigInteger.valueOf(len)).multiply(BigInteger.valueOf(totalU));
            BigInteger[] qr = r.divideAndRemainder(qB);
            BigInteger c = qr[1].signum() > 0 ? qr[0].add(BigInteger.ONE) : qr[0];
            return c.longValueExact();
        }
    }
}
