import { describe, expect, it } from 'vitest';
import { formatCpm, formatRanking, formatRate, metricNames } from './analytics';

describe('analytics helpers', () => {
    it('exposes funnel and efficiency metrics alongside CPA/ROAS/CTR', () => {
        expect(Object.keys(metricNames)).toEqual(
            expect.arrayContaining([
                'cpa',
                'roas',
                'ctr',
                'outbound_ctr',
                'hook_rate',
                'hold_rate',
                'cvr',
                'engagement_rate',
                'spend_share',
                'cpm',
            ]),
        );
    });

    it('formats percentages, CPM, and Meta rankings safely', () => {
        expect(formatRate('50', '2000')).toBe('2.50%');
        expect(formatRate('0', '0')).toBe('—');
        expect(formatCpm('25', '2000', 'USD')).toBe('USD 12.50');
        expect(formatCpm('25', '0', 'USD')).toBe('—');
        expect(formatRanking('ABOVE_AVERAGE')).toBe('Above average');
        expect(formatRanking(null)).toBeNull();
    });
});
