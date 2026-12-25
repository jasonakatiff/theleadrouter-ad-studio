export const ZERO_DECIMAL_CURRENCIES = new Set([
    'BIF',
    'CLP',
    'DJF',
    'GNF',
    'HUF',
    'IDR',
    'ISK',
    'JPY',
    'KMF',
    'KRW',
    'MGA',
    'PYG',
    'RWF',
    'TWD',
    'UGX',
    'VND',
    'VUV',
    'XAF',
    'XOF',
    'XPF',
]);

export function isZeroDecimalCurrency(currency) {
    return ZERO_DECIMAL_CURRENCIES.has(String(currency || '').trim().toUpperCase());
}

export function moneyToMinor(value, currency = 'USD') {
    const text = String(value ?? '').trim();
    const zeroDecimal = isZeroDecimalCurrency(currency);
    if (zeroDecimal) {
        if (!/^\d+$/.test(text)) {
            const code = String(currency || '').trim().toUpperCase();
            throw new Error(`Enter a nonnegative whole-number amount for ${code}.`);
        }
        const minor = BigInt(text);
        if (minor > BigInt(Number.MAX_SAFE_INTEGER)) throw new Error('Amount is too large.');
        return Number(minor);
    }
    if (!/^\d+(?:\.\d{1,2})?$/.test(text))
        throw new Error('Enter a nonnegative amount with at most two decimal places.');
    const [whole, fraction = ''] = text.split('.');
    const minor = BigInt(whole) * 100n + BigInt(fraction.padEnd(2, '0'));
    if (minor > BigInt(Number.MAX_SAFE_INTEGER)) throw new Error('Amount is too large.');
    return Number(minor);
}

export function minorToMoney(value, currency = 'USD') {
    const minor = BigInt(value || 0);
    if (isZeroDecimalCurrency(currency)) return minor.toString();
    return `${minor / 100n}.${String(minor % 100n).padStart(2, '0')}`;
}
