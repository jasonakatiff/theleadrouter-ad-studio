import { describe, expect, test } from 'vitest';
import { safeExternalUrl, safeMediaHref, safeOAuthUrl } from './safeUrl';

describe('safeExternalUrl', () => {
    test.each([
        ['https://www.facebook.com/ads/library/?id=123', 'https://www.facebook.com/ads/library/?id=123'],
        ['http://example.com/ad?ref=1', 'http://example.com/ad?ref=1'],
        ['  https://example.com/path  ', 'https://example.com/path'],
    ])('allows valid HTTP(S) URL %s', (input, expected) => {
        expect(safeExternalUrl(input)).toBe(expected);
    });

    test.each([
        null,
        undefined,
        '',
        '   ',
        'javascript:alert(1)',
        '  JaVaScRiPt:alert(1)',
        'data:text/html,<script>alert(1)</script>',
        'vbscript:msgbox(1)',
        'file:///etc/passwd',
        '//evil.example.com/phish',
        '/relative/path',
        'not a url',
    ])('rejects unsafe or non-HTTP(S) value %s', (input) => {
        expect(safeExternalUrl(input)).toBeNull();
    });
});

describe('safeOAuthUrl', () => {
    test('allows https OAuth redirects and localhost http for tests', () => {
        expect(safeOAuthUrl('https://accounts.google.com/o/oauth2/v2/auth?client_id=abc')).toBe(
            'https://accounts.google.com/o/oauth2/v2/auth?client_id=abc',
        );
        expect(safeOAuthUrl('http://localhost:8000/mock-oauth')).toBe(
            'http://localhost:8000/mock-oauth',
        );
    });

    test.each([
        'http://accounts.google.com/o/oauth2/v2/auth',
        'javascript:alert(1)',
        '//evil.example.com/oauth',
        '',
        null,
    ])('rejects insecure OAuth redirect %s', (input) => {
        expect(safeOAuthUrl(input)).toBeNull();
    });
});

describe('safeMediaHref', () => {
    test.each([
        ['/uploads/abc.png', '/uploads/abc.png'],
        ['https://cdn.example.com/ad.mp4', 'https://cdn.example.com/ad.mp4'],
        ['blob:https://app.example.com/1234', 'blob:https://app.example.com/1234'],
    ])('allows safe media link %s', (input, expected) => {
        expect(safeMediaHref(input)).toBe(expected);
    });

    test.each([
        'javascript:alert(1)',
        'data:text/html,<script>alert(1)</script>',
        '//evil.example.com/file.png',
        'file:///etc/passwd',
        '',
        null,
    ])('rejects unsafe media link %s', (input) => {
        expect(safeMediaHref(input)).toBeNull();
    });
});
