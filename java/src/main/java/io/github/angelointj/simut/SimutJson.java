package io.github.angelointj.simut;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Minimal, zero-dependency RFC 8259 JSON parser and serializer.
 * Text is serialized as direct UTF-8: a non-ASCII character is never written as a {@code &#92;uXXXX} escape, because
 * the firmware's string reader (WebManager_Commit.cpp) does not decode one. The exception is a control character
 * below U+0020, which RFC 8259 requires to be escaped: {@code \b \f \n \r \t}, else {@code &#92;u00XX}.
 * The parser refuses a control character that arrives raw inside a string, as the RFC does.
 */
final class SimutJson {
    /**
     * Maximum container nesting accepted by the recursive-descent parser. SIMUT responses never nest
     * deeper than ~5 levels; the cap prevents a malicious device or an HTTP MITM from crashing the caller's
     * thread with a {@link StackOverflowError} via deeply nested arrays.
     */
    static final int MAX_DEPTH = 64;

    private final String src;
    private int pos;
    private int depth;

    private SimutJson(String src) {
        this.src = src;
        this.pos = 0;
    }

    static Object parse(String json) {
        if (json == null) {
            throw new SimutException("JSON input is null");
        }
        SimutJson p = new SimutJson(json);
        p.skipWs();
        Object val = p.readValue();
        p.skipWs();
        if (p.pos != p.src.length()) {
            throw new SimutException("Unexpected trailing JSON at position " + p.pos);
        }
        return val;
    }

    @SuppressWarnings("unchecked")
    static Map<String, Object> parseObject(String json) {
        Object val = parse(json);
        if (!(val instanceof Map<?, ?> map)) {
            throw new SimutException("Expected JSON object");
        }
        return (Map<String, Object>) map;
    }

    @SuppressWarnings("unchecked")
    static List<Object> parseArray(String json) {
        Object val = parse(json);
        if (!(val instanceof List<?> list)) {
            throw new SimutException("Expected JSON array");
        }
        return (List<Object>) list;
    }

    static String stringify(Object value) {
        StringBuilder sb = new StringBuilder();
        writeValue(value, sb);
        return sb.toString();
    }

    private static void writeValue(Object value, StringBuilder sb) {
        if (value == null) {
            sb.append("null");
        } else if (value instanceof Boolean b) {
            sb.append(b ? "true" : "false");
        } else if (value instanceof Double d) {
            if (!Double.isFinite(d)) {
                throw new IllegalArgumentException("Non-finite double cannot be serialized to JSON: " + d);
            }
            sb.append(d.toString());
        } else if (value instanceof Float f) {
            if (!Float.isFinite(f)) {
                throw new IllegalArgumentException("Non-finite float cannot be serialized to JSON: " + f);
            }
            sb.append(f.toString());
        } else if (value instanceof BigDecimal d) {
            sb.append(d.toPlainString()); // toString() writes 1E+7: no exponent reaches a reader that refuses one
        } else if (value instanceof Number n) {
            sb.append(n.toString());
        } else if (value instanceof String s) {
            writeString(s, sb);
        } else if (value instanceof Map<?, ?> map) {
            sb.append('{');
            boolean first = true;
            for (Map.Entry<?, ?> e : map.entrySet()) {
                if (!first) sb.append(',');
                first = false;
                writeString(String.valueOf(e.getKey()), sb);
                sb.append(':');
                writeValue(e.getValue(), sb);
            }
            sb.append('}');
        } else if (value instanceof Iterable<?> it) {
            sb.append('[');
            boolean first = true;
            for (Object item : it) {
                if (!first) sb.append(',');
                first = false;
                writeValue(item, sb);
            }
            sb.append(']');
        } else {
            writeString(value.toString(), sb);
        }
    }

    private static void writeString(String s, StringBuilder sb) {
        sb.append('"');
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            switch (c) {
                case '"' -> sb.append("\\\"");
                case '\\' -> sb.append("\\\\");
                case '\b' -> sb.append("\\b");
                case '\f' -> sb.append("\\f");
                case '\n' -> sb.append("\\n");
                case '\r' -> sb.append("\\r");
                case '\t' -> sb.append("\\t");
                default -> {
                    if (c < 0x20) {
                        sb.append(String.format("\\u%04x", (int) c));
                    } else {
                        sb.append(c);
                    }
                }
            }
        }
        sb.append('"');
    }

    private void skipWs() {
        while (pos < src.length()) {
            char c = src.charAt(pos);
            if (c == ' ' || c == '\t' || c == '\n' || c == '\r') {
                pos++;
            } else {
                break;
            }
        }
    }

    private Object readValue() {
        skipWs();
        if (pos >= src.length()) {
            throw new SimutException("Unexpected end of JSON");
        }
        char c = src.charAt(pos);
        return switch (c) {
            case '{' -> readObject();
            case '[' -> readArray();
            case '"' -> readString();
            case 't', 'f' -> readBoolean();
            case 'n' -> readNull();
            default -> {
                if (c == '-' || (c >= '0' && c <= '9')) {
                    yield readNumber();
                }
                throw new SimutException("Unexpected character '" + SimutClient.excerpt(String.valueOf(c)) + "' at " + pos);
            }
        };
    }

    private Map<String, Object> readObject() {
        enter();
        pos++; // '{'
        Map<String, Object> map = new LinkedHashMap<>();
        skipWs();
        if (pos < src.length() && src.charAt(pos) == '}') {
            pos++;
            depth--;
            return map;
        }
        while (true) {
            skipWs();
            if (pos >= src.length() || src.charAt(pos) != '"') {
                throw new SimutException("Expected string key at " + pos);
            }
            String key = readString();
            skipWs();
            expect(':');
            Object val = readValue();
            map.put(key, val);
            skipWs();
            if (pos < src.length() && src.charAt(pos) == ',') {
                pos++;
            } else if (pos < src.length() && src.charAt(pos) == '}') {
                pos++;
                depth--;
                return map;
            } else {
                throw new SimutException("Expected ',' or '}' at " + pos);
            }
        }
    }

    private List<Object> readArray() {
        enter();
        pos++; // '['
        List<Object> list = new ArrayList<>();
        skipWs();
        if (pos < src.length() && src.charAt(pos) == ']') {
            pos++;
            depth--;
            return list;
        }
        while (true) {
            list.add(readValue());
            skipWs();
            if (pos < src.length() && src.charAt(pos) == ',') {
                pos++;
            } else if (pos < src.length() && src.charAt(pos) == ']') {
                pos++;
                depth--;
                return list;
            } else {
                throw new SimutException("Expected ',' or ']' at " + pos);
            }
        }
    }

    private String readString() {
        pos++; // '"'
        StringBuilder sb = new StringBuilder();
        while (pos < src.length()) {
            char c = src.charAt(pos++);
            if (c == '"') {
                return sb.toString();
            }
            if (c == '\\') {
                if (pos >= src.length()) {
                    throw new SimutException("Unterminated escape in JSON string");
                }
                char esc = src.charAt(pos++);
                switch (esc) {
                    case '"', '\\', '/' -> sb.append(esc);
                    case 'b' -> sb.append('\b');
                    case 'f' -> sb.append('\f');
                    case 'n' -> sb.append('\n');
                    case 'r' -> sb.append('\r');
                    case 't' -> sb.append('\t');
                    case 'u' -> {
                        if (pos + 4 > src.length()) {
                            throw new SimutException("Invalid \\u escape at " + pos);
                        }
                        // Integer.parseInt would accept a sign ("+04A") and throws NumberFormatException,
                        // which is not a SimutException; decode the 4 hex digits strictly by hand.
                        int code = 0;
                        for (int k = 0; k < 4; k++) {
                            char h = src.charAt(pos + k);
                            int digit = (h >= '0' && h <= '9') ? h - '0'
                                : (h >= 'a' && h <= 'f') ? h - 'a' + 10
                                : (h >= 'A' && h <= 'F') ? h - 'A' + 10
                                : -1;
                            if (digit < 0) {
                                throw new SimutException("Invalid \\u escape at " + pos);
                            }
                            code = (code << 4) | digit;
                        }
                        sb.append((char) code);
                        pos += 4;
                    }
                    default -> throw new SimutException("Invalid escape \\" + esc);
                }
            } else {
                if (c < 0x20) {
                    throw new SimutException(String.format("Unescaped control character U+%04X in JSON string at %d", (int) c, pos - 1));
                }
                sb.append(c);
            }
        }
        throw new SimutException("Unterminated JSON string");
    }

    private Boolean readBoolean() {
        if (src.startsWith("true", pos)) {
            pos += 4;
            return Boolean.TRUE;
        }
        if (src.startsWith("false", pos)) {
            pos += 5;
            return Boolean.FALSE;
        }
        throw new SimutException("Invalid boolean at " + pos);
    }

    private Object readNull() {
        if (src.startsWith("null", pos)) {
            pos += 4;
            return null;
        }
        throw new SimutException("Invalid null at " + pos);
    }

    /**
     * Strict RFC 8259 number grammar: {@code -? (0 | [1-9][0-9]*) (. [0-9]+)? ([eE] [+-]? [0-9]+)?}.
     * Only ASCII digits are accepted ({@link Character#isDigit} would also accept e.g. Arabic-Indic digits,
     * which {@link Long#valueOf} then silently converts).
     */
    private Number readNumber() {
        int start = pos;
        boolean isFloat = false;
        if (src.charAt(pos) == '-') pos++;
        if (pos < src.length() && src.charAt(pos) == '0') {
            pos++;
            if (pos < src.length() && isAsciiDigit(src.charAt(pos))) {
                throw new SimutException("Leading zeros are not allowed in JSON number at " + start);
            }
        } else if (skipDigits() == 0) {
            throw new SimutException("Invalid number at " + start);
        }
        if (pos < src.length() && src.charAt(pos) == '.') {
            isFloat = true;
            pos++;
            if (skipDigits() == 0) {
                throw new SimutException("Digit expected after '.' in JSON number at " + start);
            }
        }
        if (pos < src.length() && (src.charAt(pos) == 'e' || src.charAt(pos) == 'E')) {
            isFloat = true;
            pos++;
            if (pos < src.length() && (src.charAt(pos) == '+' || src.charAt(pos) == '-')) pos++;
            if (skipDigits() == 0) {
                throw new SimutException("Digit expected in exponent of JSON number at " + start);
            }
        }
        String num = src.substring(start, pos);
        try {
            if (isFloat) {
                Double d = Double.valueOf(num);
                if (!Double.isFinite(d)) {
                    throw new SimutException("Number out of finite double range '" + SimutClient.excerpt(num) + "' at " + start);
                }
                return d;
            }
            return Long.valueOf(num);
        } catch (NumberFormatException e) {
            throw new SimutException("Invalid number '" + SimutClient.excerpt(num) + "' at " + start, e);
        }
    }

    private int skipDigits() {
        int from = pos;
        while (pos < src.length() && isAsciiDigit(src.charAt(pos))) pos++;
        return pos - from;
    }

    private static boolean isAsciiDigit(char c) {
        return c >= '0' && c <= '9';
    }

    private void enter() {
        if (++depth > MAX_DEPTH) {
            throw new SimutException("JSON nesting deeper than " + MAX_DEPTH + " at " + pos);
        }
    }

    private void expect(char ch) {
        if (pos >= src.length() || src.charAt(pos) != ch) {
            throw new SimutException("Expected '" + ch + "' at " + pos);
        }
        pos++;
    }
}
