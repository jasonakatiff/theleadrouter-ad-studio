import { formatDeliveryTime } from './delivery';
import { formatRanking } from './analytics';

export const CONVERSION_EVENTS = [
    { id: 'offsite_conversion.fb_pixel_lead', label: 'Website leads' },
    { id: 'offsite_conversion.fb_pixel_purchase', label: 'Website purchases' },
    { id: 'lead', label: 'Leads' },
    { id: 'purchase', label: 'Purchases' },
];

export const DATE_RANGE_OPTIONS = [
    { days: 7, label: 'Last 7 days' },
    { days: 14, label: 'Last 14 days' },
    { days: 28, label: 'Last 28 days' },
    { days: 30, label: 'Last 30 days' },
    { days: 90, label: 'Last 90 days' },
];

export const STATUS_FILTER_OPTIONS = [
    { id: 'all', label: 'All statuses' },
    { id: 'active', label: 'Active' },
    { id: 'paused', label: 'Paused / Off' },
    { id: 'pending', label: 'In review' },
    { id: 'issues', label: 'Issues / Disapproved' },
];

export const COLUMN_CATEGORIES = [
    'Delivery & Spend',
    'Conversions & Results',
    'Clicks & Traffic',
    'Video Engagement',
    'Social & Meta Rankings',
    'Creative Metadata',
];

const fmtInt = (n) => (n == null || !Number.isFinite(n) ? '—' : Math.round(n).toLocaleString());
const fmtPct = (n) => (n == null || !Number.isFinite(n) ? '—' : `${(n * 100).toFixed(2)}%`);
const fmtMoney = (n, currency) => {
    if (n == null || !Number.isFinite(n)) return '—';
    const formatted = n.toLocaleString(undefined, {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
    });
    return currency ? `${currency} ${formatted}` : `$${formatted}`;
};
const fmtRoas = (n) => (n == null || !Number.isFinite(n) ? '—' : `${n.toFixed(2)}x`);
const fmtSec = (n) => (n == null || !Number.isFinite(n) ? '—' : `${n.toFixed(1)}s`);

export const REPORT_COLUMNS = [
    // Delivery & Spend
    {
        id: 'delivery',
        label: 'Delivery',
        category: 'Delivery & Spend',
        numeric: false,
        sortValue: (row) => row.effective_status || '',
        format: (row) => statusBadgeInfo(row.effective_status).label,
    },
    {
        id: 'report_date',
        label: 'Date',
        category: 'Delivery & Spend',
        numeric: false,
        sortValue: (row) => row.report_date || '',
        format: (row) => row.report_date || '—',
    },
    {
        id: 'spend',
        label: 'Amount spent',
        category: 'Delivery & Spend',
        numeric: true,
        sortValue: (row) => row.spendNum,
        format: (row) => fmtMoney(row.spendNum, row.currency),
    },
    {
        id: 'impressions',
        label: 'Impressions',
        category: 'Delivery & Spend',
        numeric: true,
        sortValue: (row) => row.impressionsNum,
        format: (row) => fmtInt(row.impressionsNum),
    },
    {
        id: 'cpm',
        label: 'CPM',
        category: 'Delivery & Spend',
        numeric: true,
        sortValue: (row) => row.cpm ?? -1,
        format: (row) => fmtMoney(row.cpm, row.currency),
    },
    {
        id: 'imported_at',
        label: 'Last synced',
        category: 'Delivery & Spend',
        numeric: false,
        sortValue: (row) => row.imported_at || '',
        format: (row) => formatDeliveryTime(row.imported_at),
    },
    // Conversions & Results
    {
        id: 'results',
        label: 'Results',
        category: 'Conversions & Results',
        numeric: true,
        sortValue: (row) => row.resultsNum,
        format: (row) => fmtInt(row.resultsNum),
    },
    {
        id: 'cost_per_result',
        label: 'Cost per result',
        category: 'Conversions & Results',
        numeric: true,
        sortValue: (row) => row.costPerResult ?? -1,
        format: (row) => fmtMoney(row.costPerResult, row.currency),
    },
    {
        id: 'cvr',
        label: 'CVR',
        category: 'Conversions & Results',
        numeric: true,
        sortValue: (row) => row.cvr ?? -1,
        format: (row) => fmtPct(row.cvr),
    },
    {
        id: 'conversion_value',
        label: 'Conversion value',
        category: 'Conversions & Results',
        numeric: true,
        sortValue: (row) => row.conversionValueNum ?? -1,
        format: (row) =>
            row.conversionValueNum != null ? fmtMoney(row.conversionValueNum, row.currency) : '—',
    },
    {
        id: 'roas',
        label: 'ROAS',
        category: 'Conversions & Results',
        numeric: true,
        sortValue: (row) => row.roas ?? -1,
        format: (row) => fmtRoas(row.roas),
    },
    // Clicks & Traffic
    {
        id: 'clicks',
        label: 'Clicks (all)',
        category: 'Clicks & Traffic',
        numeric: true,
        sortValue: (row) => row.clicksNum,
        format: (row) => fmtInt(row.clicksNum),
    },
    {
        id: 'ctr',
        label: 'CTR (all)',
        category: 'Clicks & Traffic',
        numeric: true,
        sortValue: (row) => row.ctr ?? -1,
        format: (row) => fmtPct(row.ctr),
    },
    {
        id: 'cpc',
        label: 'CPC (all)',
        category: 'Clicks & Traffic',
        numeric: true,
        sortValue: (row) => row.cpc ?? -1,
        format: (row) => fmtMoney(row.cpc, row.currency),
    },
    {
        id: 'outbound_clicks',
        label: 'Outbound clicks',
        category: 'Clicks & Traffic',
        numeric: true,
        sortValue: (row) => row.outboundClicksNum ?? -1,
        format: (row) => fmtInt(row.outboundClicksNum),
    },
    {
        id: 'outbound_ctr',
        label: 'Outbound CTR',
        category: 'Clicks & Traffic',
        numeric: true,
        sortValue: (row) => row.outboundCtr ?? -1,
        format: (row) => fmtPct(row.outboundCtr),
    },
    {
        id: 'cost_per_outbound_click',
        label: 'Cost / outbound click',
        category: 'Clicks & Traffic',
        numeric: true,
        sortValue: (row) => row.costPerOutboundClick ?? -1,
        format: (row) => fmtMoney(row.costPerOutboundClick, row.currency),
    },
    // Video Engagement
    {
        id: 'video_3s_views',
        label: '3-second video plays',
        category: 'Video Engagement',
        numeric: true,
        sortValue: (row) => row.video3sNum ?? -1,
        format: (row) => fmtInt(row.video3sNum),
    },
    {
        id: 'hook_rate',
        label: 'Hook rate (3s)',
        category: 'Video Engagement',
        numeric: true,
        sortValue: (row) => row.hookRate ?? -1,
        format: (row) => fmtPct(row.hookRate),
    },
    {
        id: 'thruplays',
        label: 'ThruPlays',
        category: 'Video Engagement',
        numeric: true,
        sortValue: (row) => row.thruplaysNum ?? -1,
        format: (row) => fmtInt(row.thruplaysNum),
    },
    {
        id: 'hold_rate',
        label: 'Hold rate',
        category: 'Video Engagement',
        numeric: true,
        sortValue: (row) => row.holdRate ?? -1,
        format: (row) => fmtPct(row.holdRate),
    },
    {
        id: 'cost_per_thruplay',
        label: 'Cost per ThruPlay',
        category: 'Video Engagement',
        numeric: true,
        sortValue: (row) => row.costPerThruplay ?? -1,
        format: (row) => fmtMoney(row.costPerThruplay, row.currency),
    },
    {
        id: 'video_p25',
        label: 'Video plays at 25%',
        category: 'Video Engagement',
        numeric: true,
        sortValue: (row) => row.videoP25Num ?? -1,
        format: (row) => fmtInt(row.videoP25Num),
    },
    {
        id: 'video_p50',
        label: 'Video plays at 50%',
        category: 'Video Engagement',
        numeric: true,
        sortValue: (row) => row.videoP50Num ?? -1,
        format: (row) => fmtInt(row.videoP50Num),
    },
    {
        id: 'video_p75',
        label: 'Video plays at 75%',
        category: 'Video Engagement',
        numeric: true,
        sortValue: (row) => row.videoP75Num ?? -1,
        format: (row) => fmtInt(row.videoP75Num),
    },
    {
        id: 'video_p95',
        label: 'Video plays at 95%',
        category: 'Video Engagement',
        numeric: true,
        sortValue: (row) => row.videoP95Num ?? -1,
        format: (row) => fmtInt(row.videoP95Num),
    },
    {
        id: 'video_p100',
        label: 'Video plays at 100%',
        category: 'Video Engagement',
        numeric: true,
        sortValue: (row) => row.videoP100Num ?? -1,
        format: (row) => fmtInt(row.videoP100Num),
    },
    {
        id: 'video_avg_watch_seconds',
        label: 'Video avg play time',
        category: 'Video Engagement',
        numeric: true,
        sortValue: (row) => row.videoAvgWatchNum ?? -1,
        format: (row) => fmtSec(row.videoAvgWatchNum),
    },
    // Social & Meta Rankings
    {
        id: 'engagements',
        label: 'Post engagements',
        category: 'Social & Meta Rankings',
        numeric: true,
        sortValue: (row) => row.engagementsNum ?? -1,
        format: (row) => fmtInt(row.engagementsNum),
    },
    {
        id: 'engagement_rate',
        label: 'Engagement rate',
        category: 'Social & Meta Rankings',
        numeric: true,
        sortValue: (row) => row.engagementRate ?? -1,
        format: (row) => fmtPct(row.engagementRate),
    },
    {
        id: 'quality_ranking',
        label: 'Quality ranking',
        category: 'Social & Meta Rankings',
        numeric: false,
        sortValue: (row) => row.quality_ranking || '',
        format: (row) => formatRanking(row.quality_ranking) || '—',
    },
    {
        id: 'engagement_rate_ranking',
        label: 'Engagement ranking',
        category: 'Social & Meta Rankings',
        numeric: false,
        sortValue: (row) => row.engagement_rate_ranking || '',
        format: (row) => formatRanking(row.engagement_rate_ranking) || '—',
    },
    {
        id: 'conversion_rate_ranking',
        label: 'Conversion ranking',
        category: 'Social & Meta Rankings',
        numeric: false,
        sortValue: (row) => row.conversion_rate_ranking || '',
        format: (row) => formatRanking(row.conversion_rate_ranking) || '—',
    },
    // Creative Metadata
    {
        id: 'meta_visual_style',
        label: 'Visual style',
        category: 'Creative Metadata',
        numeric: false,
        sortValue: (row) => row.metaVisualStyle || '',
        format: (row) => row.metaVisualStyle || '—',
    },
    {
        id: 'meta_messaging_angle',
        label: 'Messaging angle',
        category: 'Creative Metadata',
        numeric: false,
        sortValue: (row) => row.metaMessagingAngle || '',
        format: (row) => row.metaMessagingAngle || '—',
    },
    {
        id: 'meta_talent_type',
        label: 'Talent format',
        category: 'Creative Metadata',
        numeric: false,
        sortValue: (row) => row.metaTalentType || '',
        format: (row) => (row.metaTalentType ? row.metaTalentType.replaceAll('_', ' ') : '—'),
    },
    {
        id: 'meta_lighting',
        label: 'Lighting',
        category: 'Creative Metadata',
        numeric: false,
        sortValue: (row) => row.metaLighting || '',
        format: (row) => row.metaLighting || '—',
    },
    {
        id: 'meta_creator',
        label: 'Creator',
        category: 'Creative Metadata',
        numeric: false,
        sortValue: (row) => row.metaCreator || '',
        format: (row) => row.metaCreator || 'Unknown',
    },
];

export const COLUMN_BY_ID = Object.fromEntries(REPORT_COLUMNS.map((col) => [col.id, col]));

export const DEFAULT_REPORT_VIEWS = [
    {
        id: 'preset:performance',
        name: 'Performance',
        description: 'Facebook Ads Manager default — delivery, results, cost per result, spend, impressions, CPM, clicks, and CTR.',
        isBuiltIn: true,
        group_by: 'ad',
        sort_by: 'spend',
        sort_dir: 'desc',
        columns: ['delivery', 'results', 'cost_per_result', 'spend', 'impressions', 'cpm', 'clicks', 'ctr', 'cpc'],
    },
    {
        id: 'preset:performance-clicks',
        name: 'Performance and Clicks',
        description: 'Compare results alongside all clicks, outbound clicks, outbound CTR, and cost per outbound click.',
        isBuiltIn: true,
        group_by: 'ad',
        sort_by: 'spend',
        sort_dir: 'desc',
        columns: [
            'delivery',
            'results',
            'cost_per_result',
            'spend',
            'impressions',
            'cpm',
            'clicks',
            'ctr',
            'cpc',
            'outbound_clicks',
            'outbound_ctr',
            'cost_per_outbound_click',
        ],
    },
    {
        id: 'preset:video-engagement',
        name: 'Video Engagement',
        description: 'Hook rate (3s), hold rate (ThruPlay), retention milestones (25%–100%), and average play time.',
        isBuiltIn: true,
        group_by: 'ad',
        sort_by: 'video_3s_views',
        sort_dir: 'desc',
        columns: [
            'delivery',
            'impressions',
            'video_3s_views',
            'hook_rate',
            'thruplays',
            'hold_rate',
            'cost_per_thruplay',
            'video_p25',
            'video_p50',
            'video_p75',
            'video_p95',
            'video_p100',
            'video_avg_watch_seconds',
            'spend',
        ],
    },
    {
        id: 'preset:engagement',
        name: 'Engagement',
        description: 'Post engagements, engagement rate, and Meta quality, engagement, and conversion rankings.',
        isBuiltIn: true,
        group_by: 'ad',
        sort_by: 'engagements',
        sort_dir: 'desc',
        columns: [
            'delivery',
            'impressions',
            'engagements',
            'engagement_rate',
            'quality_ranking',
            'engagement_rate_ranking',
            'conversion_rate_ranking',
            'clicks',
            'spend',
        ],
    },
    {
        id: 'preset:creative-funnel',
        name: 'Creative Funnel',
        description: 'Full creative causation view — hook, hold, outbound CTR, CVR, CPA, ROAS, and creative traits.',
        isBuiltIn: true,
        group_by: 'ad',
        sort_by: 'spend',
        sort_dir: 'desc',
        columns: [
            'delivery',
            'spend',
            'impressions',
            'cpm',
            'hook_rate',
            'hold_rate',
            'outbound_ctr',
            'results',
            'cvr',
            'cost_per_result',
            'roas',
            'quality_ranking',
            'meta_visual_style',
            'meta_messaging_angle',
        ],
    },
    {
        id: 'preset:delivery-daily',
        name: 'Delivery (Daily)',
        description: 'Day-by-day delivery and sync timestamps for each ad in account timezone.',
        isBuiltIn: true,
        group_by: 'daily',
        sort_by: 'report_date',
        sort_dir: 'desc',
        columns: ['report_date', 'delivery', 'impressions', 'clicks', 'outbound_ctr', 'spend', 'cpm', 'imported_at'],
    },
];

export function statusBucket(effectiveStatus) {
    const upper = String(effectiveStatus || '').toUpperCase();
    if (!upper) return 'pending';
    if (upper === 'ACTIVE') return 'active';
    if (upper.includes('PAUSED') || upper === 'ARCHIVED' || upper === 'DELETED') return 'paused';
    if (upper.includes('PENDING') || upper.includes('PROCESS')) return 'pending';
    return 'issues';
}

export function statusBadgeInfo(effectiveStatus) {
    const upper = String(effectiveStatus || '').toUpperCase();
    if (!upper) return { label: 'Awaiting status', dotClass: 'bg-gray-400', bucket: 'pending' };
    if (upper === 'ACTIVE') return { label: 'Active', dotClass: 'bg-emerald-500', bucket: 'active' };
    if (upper === 'PAUSED') return { label: 'Off', dotClass: 'bg-gray-400', bucket: 'paused' };
    if (upper === 'ADSET_PAUSED') return { label: 'Ad set off', dotClass: 'bg-gray-400', bucket: 'paused' };
    if (upper === 'CAMPAIGN_PAUSED') return { label: 'Campaign off', dotClass: 'bg-gray-400', bucket: 'paused' };
    if (upper.includes('PENDING') || upper.includes('PROCESS')) {
        return { label: 'In review', dotClass: 'bg-amber-500', bucket: 'pending' };
    }
    const clean = upper.replaceAll('_', ' ').toLowerCase().replace(/^./, (c) => c.toUpperCase());
    return { label: clean, dotClass: 'bg-red-500', bucket: 'issues' };
}

function toNum(value) {
    if (value === null || value === undefined || value === '') return null;
    const n = Number(value);
    return Number.isFinite(n) ? n : null;
}

export function actionTotal(list, eventType) {
    if (!Array.isArray(list)) return null;
    let total = 0;
    let matched = false;
    for (const item of list) {
        if (item?.action_type === eventType) {
            const val = Number(item.value);
            if (Number.isFinite(val)) {
                total += val;
                matched = true;
            }
        }
    }
    return matched ? total : 0;
}

function withDerivedRatios(base) {
    const imp = base.impressionsNum || 0;
    const clicks = base.clicksNum || 0;
    const spend = base.spendNum || 0;
    const outClicks = base.outboundClicksNum;
    const results = base.resultsNum || 0;
    const convVal = base.conversionValueNum;
    const v3s = base.video3sNum;
    const thru = base.thruplaysNum;
    const eng = base.engagementsNum;
    const cvrDenom = outClicks != null ? outClicks : clicks;
    return {
        ...base,
        cpm: imp > 0 ? (spend * 1000) / imp : null,
        ctr: imp > 0 ? clicks / imp : null,
        cpc: clicks > 0 ? spend / clicks : null,
        outboundCtr: imp > 0 && outClicks != null ? outClicks / imp : null,
        costPerOutboundClick: outClicks != null && outClicks > 0 ? spend / outClicks : null,
        costPerResult: results > 0 ? spend / results : null,
        cvr: cvrDenom > 0 ? results / cvrDenom : null,
        roas: spend > 0 && convVal != null ? convVal / spend : null,
        hookRate: imp > 0 && v3s != null && v3s > 0 ? v3s / imp : null,
        holdRate: v3s != null && v3s > 0 && thru != null ? thru / v3s : null,
        costPerThruplay: thru != null && thru > 0 ? spend / thru : null,
        engagementRate: imp > 0 && eng != null ? eng / imp : null,
    };
}

export function enrichReportRow(row, conversionEvent = 'offsite_conversion.fb_pixel_lead') {
    const meta = row.creative_snapshot?.metadata || {};
    const resultsNum = actionTotal(row.actions, conversionEvent) ?? 0;
    const conversionValueNum = row.action_values
        ? actionTotal(row.action_values, conversionEvent)
        : null;
    return withDerivedRatios({
        ...row,
        impressionsNum: toNum(row.impressions) ?? 0,
        clicksNum: toNum(row.clicks) ?? 0,
        spendNum: toNum(row.spend) ?? 0,
        outboundClicksNum: toNum(row.outbound_clicks),
        resultsNum,
        conversionValueNum,
        video3sNum: toNum(row.video_3s_views),
        thruplaysNum: toNum(row.thruplays),
        videoP25Num: toNum(row.video_p25),
        videoP50Num: toNum(row.video_p50),
        videoP75Num: toNum(row.video_p75),
        videoP95Num: toNum(row.video_p95),
        videoP100Num: toNum(row.video_p100),
        videoAvgWatchNum: toNum(row.video_avg_watch_seconds),
        engagementsNum: toNum(row.engagements),
        metaVisualStyle: meta.visual_style && meta.visual_style !== 'unknown' ? meta.visual_style : '',
        metaMessagingAngle:
            meta.messaging_angle && meta.messaging_angle !== 'unknown' ? meta.messaging_angle : '',
        metaTalentType: meta.talent_type && meta.talent_type !== 'unknown' ? meta.talent_type : '',
        metaLighting: meta.lighting && meta.lighting !== 'unknown' ? meta.lighting : '',
        metaCreator: row.creative_created_by_name || '',
    });
}

function addNullable(acc, value) {
    if (value == null) return acc;
    return (acc ?? 0) + value;
}

export function aggregateRowsByAd(rows, conversionEvent = 'offsite_conversion.fb_pixel_lead') {
    const byAd = new Map();
    for (const raw of rows || []) {
        const row = enrichReportRow(raw, conversionEvent);
        const key = `${row.account_id}:${row.fb_ad_id}:${row.currency || ''}`;
        const existing = byAd.get(key);
        if (!existing) {
            byAd.set(key, {
                ...row,
                id: key,
                daysCount: 1,
                minDate: row.report_date,
                maxDate: row.report_date,
                _watchWeight: row.videoAvgWatchNum != null ? Math.max(1, row.video3sNum || 1) : 0,
                _watchWeightedSum:
                    row.videoAvgWatchNum != null
                        ? row.videoAvgWatchNum * Math.max(1, row.video3sNum || 1)
                        : 0,
            });
            continue;
        }
        existing.daysCount += 1;
        if (row.report_date && (!existing.minDate || row.report_date < existing.minDate)) {
            existing.minDate = row.report_date;
        }
        if (row.report_date && (!existing.maxDate || row.report_date > existing.maxDate)) {
            existing.maxDate = row.report_date;
            // Keep latest rankings & sync time from most recent day
            if (row.quality_ranking) existing.quality_ranking = row.quality_ranking;
            if (row.engagement_rate_ranking) existing.engagement_rate_ranking = row.engagement_rate_ranking;
            if (row.conversion_rate_ranking) existing.conversion_rate_ranking = row.conversion_rate_ranking;
            if (row.imported_at) existing.imported_at = row.imported_at;
        }
        existing.impressionsNum += row.impressionsNum;
        existing.clicksNum += row.clicksNum;
        existing.spendNum += row.spendNum;
        existing.resultsNum += row.resultsNum;
        existing.outboundClicksNum = addNullable(existing.outboundClicksNum, row.outboundClicksNum);
        existing.conversionValueNum = addNullable(existing.conversionValueNum, row.conversionValueNum);
        existing.video3sNum = addNullable(existing.video3sNum, row.video3sNum);
        existing.thruplaysNum = addNullable(existing.thruplaysNum, row.thruplaysNum);
        existing.videoP25Num = addNullable(existing.videoP25Num, row.videoP25Num);
        existing.videoP50Num = addNullable(existing.videoP50Num, row.videoP50Num);
        existing.videoP75Num = addNullable(existing.videoP75Num, row.videoP75Num);
        existing.videoP95Num = addNullable(existing.videoP95Num, row.videoP95Num);
        existing.videoP100Num = addNullable(existing.videoP100Num, row.videoP100Num);
        existing.engagementsNum = addNullable(existing.engagementsNum, row.engagementsNum);
        if (row.videoAvgWatchNum != null) {
            const w = Math.max(1, row.video3sNum || 1);
            existing._watchWeight += w;
            existing._watchWeightedSum += row.videoAvgWatchNum * w;
        }
    }
    return Array.from(byAd.values()).map((item) => {
        const videoAvgWatchNum =
            item._watchWeight > 0 ? item._watchWeightedSum / item._watchWeight : null;
        const reportDate =
            item.minDate && item.maxDate && item.minDate !== item.maxDate
                ? `${item.minDate} – ${item.maxDate}`
                : item.maxDate || item.report_date;
        return withDerivedRatios({
            ...item,
            report_date: reportDate,
            videoAvgWatchNum,
        });
    });
}

export function filterAndSortReportRows(
    rows,
    { search = '', statusFilter = 'all', sortBy = 'spend', sortDir = 'desc' } = {},
) {
    const query = String(search || '').trim().toLowerCase();
    const filtered = (rows || []).filter((row) => {
        if (statusFilter && statusFilter !== 'all' && statusBucket(row.effective_status) !== statusFilter) {
            return false;
        }
        if (!query) return true;
        const haystack = [
            row.name,
            row.fb_ad_id,
            row.account_id,
            row.metaCreator,
            row.launched_by_name,
            row.metaVisualStyle,
            row.metaMessagingAngle,
            row.metaLighting,
            row.metaTalentType,
        ]
            .filter(Boolean)
            .join(' ')
            .toLowerCase();
        return haystack.includes(query);
    });
    const col = COLUMN_BY_ID[sortBy];
    const dir = sortDir === 'asc' ? 1 : -1;
    return [...filtered].sort((a, b) => {
        if (sortBy === 'name' || !col) {
            return dir * String(a.name || '').localeCompare(String(b.name || ''));
        }
        const av = col.sortValue(a);
        const bv = col.sortValue(b);
        if (typeof av === 'number' && typeof bv === 'number') {
            return dir * (av - bv);
        }
        return dir * String(av ?? '').localeCompare(String(bv ?? ''));
    });
}

export function summarizeReportRows(rows) {
    if (!rows?.length) return null;
    const currencies = new Set(rows.map((r) => r.currency).filter(Boolean));
    const singleCurrency = currencies.size === 1 ? [...currencies][0] : null;
    const totals = {
        currency: singleCurrency,
        impressionsNum: 0,
        clicksNum: 0,
        spendNum: singleCurrency ? 0 : null,
        resultsNum: 0,
        outboundClicksNum: null,
        conversionValueNum: null,
        video3sNum: null,
        thruplaysNum: null,
        videoP25Num: null,
        videoP50Num: null,
        videoP75Num: null,
        videoP95Num: null,
        videoP100Num: null,
        engagementsNum: null,
        videoAvgWatchNum: null,
        effective_status: '',
        report_date: '',
        imported_at: '',
    };
    let watchWeight = 0;
    let watchSum = 0;
    for (const row of rows) {
        totals.impressionsNum += row.impressionsNum || 0;
        totals.clicksNum += row.clicksNum || 0;
        if (singleCurrency) totals.spendNum += row.spendNum || 0;
        totals.resultsNum += row.resultsNum || 0;
        totals.outboundClicksNum = addNullable(totals.outboundClicksNum, row.outboundClicksNum);
        if (singleCurrency) {
            totals.conversionValueNum = addNullable(
                totals.conversionValueNum,
                row.conversionValueNum,
            );
        }
        totals.video3sNum = addNullable(totals.video3sNum, row.video3sNum);
        totals.thruplaysNum = addNullable(totals.thruplaysNum, row.thruplaysNum);
        totals.videoP25Num = addNullable(totals.videoP25Num, row.videoP25Num);
        totals.videoP50Num = addNullable(totals.videoP50Num, row.videoP50Num);
        totals.videoP75Num = addNullable(totals.videoP75Num, row.videoP75Num);
        totals.videoP95Num = addNullable(totals.videoP95Num, row.videoP95Num);
        totals.videoP100Num = addNullable(totals.videoP100Num, row.videoP100Num);
        totals.engagementsNum = addNullable(totals.engagementsNum, row.engagementsNum);
        if (row.videoAvgWatchNum != null) {
            const w = Math.max(1, row.video3sNum || 1);
            watchWeight += w;
            watchSum += row.videoAvgWatchNum * w;
        }
    }
    totals.videoAvgWatchNum = watchWeight > 0 ? watchSum / watchWeight : null;
    return withDerivedRatios(totals);
}
