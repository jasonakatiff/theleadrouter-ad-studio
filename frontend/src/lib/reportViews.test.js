import { describe, expect, it } from 'vitest';
import {
    COLUMN_BY_ID,
    DEFAULT_REPORT_VIEWS,
    aggregateRowsByAd,
    filterAndSortReportRows,
    summarizeReportRows,
} from './reportViews';

const sampleDailyRows = [
    {
        id: 'row-1',
        name: 'UGC Hook A',
        account_id: 'act_1',
        fb_ad_id: 'ad_100',
        effective_status: 'ACTIVE',
        report_date: '2026-12-01',
        currency: 'USD',
        impressions: '1000',
        clicks: '40',
        spend: '20.00',
        outbound_clicks: '25',
        video_3s_views: '400',
        thruplays: '160',
        engagements: '60',
        actions: [{ action_type: 'offsite_conversion.fb_pixel_lead', value: '4' }],
        action_values: [{ action_type: 'offsite_conversion.fb_pixel_lead', value: '80' }],
        quality_ranking: 'ABOVE_AVERAGE',
        creative_created_by_name: 'Alice',
        creative_snapshot: {
            metadata_revision: 1,
            metadata: { visual_style: 'ugc handheld', messaging_angle: 'fast relief' },
        },
        imported_at: '2026-12-02T00:00:00Z',
    },
    {
        id: 'row-2',
        name: 'UGC Hook A',
        account_id: 'act_1',
        fb_ad_id: 'ad_100',
        effective_status: 'ACTIVE',
        report_date: '2026-12-02',
        currency: 'USD',
        impressions: '1000',
        clicks: '60',
        spend: '30.00',
        outbound_clicks: '25',
        video_3s_views: '600',
        thruplays: '240',
        engagements: '40',
        actions: [{ action_type: 'offsite_conversion.fb_pixel_lead', value: '6' }],
        action_values: [{ action_type: 'offsite_conversion.fb_pixel_lead', value: '120' }],
        quality_ranking: 'AVERAGE',
        creative_created_by_name: 'Alice',
        creative_snapshot: {
            metadata_revision: 1,
            metadata: { visual_style: 'ugc handheld', messaging_angle: 'fast relief' },
        },
        imported_at: '2026-12-03T00:00:00Z',
    },
    {
        id: 'row-3',
        name: 'Studio Static B',
        account_id: 'act_1',
        fb_ad_id: 'ad_200',
        effective_status: 'PAUSED',
        report_date: '2026-12-02',
        currency: 'USD',
        impressions: '500',
        clicks: '5',
        spend: '10.00',
        outbound_clicks: '4',
        video_3s_views: '0',
        thruplays: null,
        engagements: '5',
        actions: [],
        action_values: [],
        creative_created_by_name: 'Bob',
        creative_snapshot: {
            metadata_revision: 1,
            metadata: { visual_style: 'studio minimal', messaging_angle: '50% off' },
        },
        imported_at: '2026-12-03T00:00:00Z',
    },
];

describe('reportViews', () => {
    it('defines valid Facebook default views with only registered columns', () => {
        expect(DEFAULT_REPORT_VIEWS.map((v) => v.name)).toEqual(
            expect.arrayContaining([
                'Performance',
                'Performance and Clicks',
                'Video Engagement',
                'Engagement',
                'Creative Funnel',
            ]),
        );
        for (const preset of DEFAULT_REPORT_VIEWS) {
            expect(preset.columns.length).toBeGreaterThan(0);
            for (const colId of preset.columns) {
                expect(COLUMN_BY_ID[colId]).toBeDefined();
            }
        }
    });

    it('aggregates daily rows by ad and computes weighted funnel ratios', () => {
        const grouped = aggregateRowsByAd(sampleDailyRows, 'offsite_conversion.fb_pixel_lead');
        expect(grouped).toHaveLength(2);
        const adA = grouped.find((r) => r.fb_ad_id === 'ad_100');
        expect(adA.impressionsNum).toBe(2000);
        expect(adA.clicksNum).toBe(100);
        expect(adA.spendNum).toBe(50);
        expect(adA.outboundClicksNum).toBe(50);
        expect(adA.resultsNum).toBe(10);
        expect(adA.ctr).toBeCloseTo(0.05);
        expect(adA.outboundCtr).toBeCloseTo(0.025);
        expect(adA.cpm).toBeCloseTo(25);
        expect(adA.costPerResult).toBeCloseTo(5);
        expect(adA.cvr).toBeCloseTo(0.2);
        expect(adA.roas).toBeCloseTo(4);
        expect(adA.hookRate).toBeCloseTo(0.5);
        expect(adA.holdRate).toBeCloseTo(0.4);
        expect(adA.quality_ranking).toBe('AVERAGE'); // latest date wins
    });

    it('filters by status and metadata search, and computes summary totals', () => {
        const grouped = aggregateRowsByAd(sampleDailyRows, 'offsite_conversion.fb_pixel_lead');
        const activeOnly = filterAndSortReportRows(grouped, { statusFilter: 'active' });
        expect(activeOnly).toHaveLength(1);
        expect(activeOnly[0].name).toBe('UGC Hook A');

        const byStyle = filterAndSortReportRows(grouped, { search: 'studio' });
        expect(byStyle).toHaveLength(1);
        expect(byStyle[0].name).toBe('Studio Static B');

        const totals = summarizeReportRows(grouped);
        expect(totals.spendNum).toBe(60);
        expect(totals.impressionsNum).toBe(2500);
        expect(totals.resultsNum).toBe(10);
        expect(totals.cpm).toBeCloseTo(24);

        // Cross-currency rows avoid summing incompatible spend amounts
        const mixed = summarizeReportRows([
            grouped[0],
            { ...grouped[1], currency: 'EUR' },
        ]);
        expect(mixed.spendNum).toBeNull();
    });
});
