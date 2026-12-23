import { CreativePicker } from './CreativePicker';
import { AdGroupCopyFields } from './AdGroupCopyFields';
import { useEffect, useState, useCallback } from 'react';
import {
    ChevronDown,
    ChevronRight,
    ChevronUp,
    Copy,
    Layers,
    Loader,
    Plus,
    Sparkles,
    SplitSquareHorizontal,
    Trash2,
} from 'lucide-react';
import { useCampaign } from '../context/CampaignContext';
import { useToast } from '../context/ToastContext';
import { getPages, getInstagramAccounts, facebookRequest } from '../lib/facebookApi';
import { suggestCreativeGroups } from '../lib/creatives';
import {
    cloneAdGroupWithoutMedia,
    createAdGroup,
    defaultTrackingParameters,
    formatDefaultGroupName,
    isMultiGroupMode,
    moveCreativeBetweenGroups,
    resolveAdGroups,
    splitCreativesEvenly,
    validateWizard,
} from '../lib/campaignWizard';
import { SearchableSelect } from './SearchableSelect';
import { ValidationErrors } from './ValidationErrors';
import { TrackingParameters } from './TrackingParameters';

const CTA_OPTIONS = [
    'LEARN_MORE',
    'SHOP_NOW',
    'SIGN_UP',
    'CONTACT_US',
    'DOWNLOAD',
    'BOOK_NOW',
    'BUY_TICKETS',
    'GET_QUOTE',
    'DONATE_NOW',
];
const inputClass =
    'w-full px-4 py-2 border border-line-strong rounded-lg focus:ring-2 focus:ring-amber-500';

const MODE_OPTIONS = [
    {
        id: 'single',
        title: 'Single Ad Set',
        subtitle: 'Put all creatives into one ad set',
        icon: Layers,
    },
    {
        id: 'split_even',
        title: 'Even Split',
        subtitle: 'Split by ad group count or ads per group',
        icon: SplitSquareHorizontal,
    },
    {
        id: 'split_smart',
        title: 'Smart AI Split',
        subtitle: 'Group similar creatives by style & angle',
        icon: Sparkles,
    },
    {
        id: 'manual',
        title: 'Manual Ad Groups',
        subtitle: 'Add groups & clone copy without media',
        icon: Copy,
    },
];

export default function AdCreativeStep({ onNext, onBack }) {
    const {
        state,
        campaignData,
        creativeData,
        setCreativeData,
        selectedAdAccount,
        adsetData,
    } = useCampaign();
    const { showError, showSuccess } = useToast();
    const [pages, setPages] = useState([]);
    const [instagram, setInstagram] = useState([]);
    const [loading, setLoading] = useState(true);
    const [igLoading, setIgLoading] = useState(true);
    const [lookupErrors, setLookupErrors] = useState([]);
    const [igError, setIgError] = useState('');
    const [errors, setErrors] = useState([]);
    const [creativeBusy, setCreativeBusy] = useState(false);
    const [smartSplitting, setSmartSplitting] = useState(false);
    const [smartSplitMode, setSmartSplitMode] = useState('count'); // 'count' | 'per_group' | 'auto'
    const [expandedGroupId, setExpandedGroupId] = useState(null);
    const [retry, setRetry] = useState(0);
    const [igRetry, setIgRetry] = useState(0);

    const groupMode = adsetData.isExisting ? 'single' : creativeData.groupMode || 'single';
    const isABO = campaignData.budgetType === 'ABO';
    const currency = selectedAdAccount?.currency || 'USD';
    const baseAdSetName = adsetData.name || creativeData.creativeName || 'Ad Set';

    const copyMultiplier = Math.max(
        1,
        (creativeData.headlines || []).filter((text) => text.trim()).length *
            (creativeData.bodies || []).filter((text) => text.trim()).length,
    );

    const update = useCallback(
        (field, value) =>
            setCreativeData((previous) => {
                const next = { ...previous, [field]: value };
                if (
                    previous.groupMode === 'split_even' &&
                    previous.splitBy === 'per_group' &&
                    !adsetData.isExisting &&
                    (field === 'headlines' || field === 'bodies')
                ) {
                    const mult = Math.max(
                        1,
                        (next.headlines || []).filter((t) => t.trim()).length *
                            (next.bodies || []).filter((t) => t.trim()).length,
                    );
                    next.adGroups = splitCreativesEvenly(next.creatives || [], {
                        splitBy: next.splitBy,
                        splitValue: next.splitValue || 2,
                        baseName: adsetData.name || next.creativeName || '',
                        copyMultiplier: mult,
                        previousGroups: next.adGroups || [],
                    });
                }
                return next;
            }),
        [setCreativeData, adsetData.isExisting, adsetData.name],
    );

    const changeCreatives = useCallback(
        (change) =>
            setCreativeData((previous) => {
                const nextCreatives = change(previous.creatives || []);
                if (previous.groupMode === 'split_even' && !adsetData.isExisting) {
                    const mult = Math.max(
                        1,
                        (previous.headlines || []).filter((t) => t.trim()).length *
                            (previous.bodies || []).filter((t) => t.trim()).length,
                    );
                    return {
                        ...previous,
                        creatives: nextCreatives,
                        adGroups: splitCreativesEvenly(nextCreatives, {
                            splitBy: previous.splitBy || 'count',
                            splitValue: previous.splitValue || 2,
                            baseName: adsetData.name || previous.creativeName || '',
                            copyMultiplier: mult,
                            previousGroups: previous.adGroups || [],
                        }),
                    };
                }
                if (previous.groupMode === 'split_smart' && !adsetData.isExisting) {
                    const validIds = new Set(nextCreatives.map((item) => item.id));
                    return {
                        ...previous,
                        creatives: nextCreatives,
                        adGroups: (previous.adGroups || [])
                            .map((group) => ({
                                ...group,
                                creativeIds: (group.creativeIds || []).filter((id) =>
                                    validIds.has(id),
                                ),
                            }))
                            .filter((group) => group.creativeIds.length > 0),
                    };
                }
                return { ...previous, creatives: nextCreatives };
            }),
        [setCreativeData, adsetData.isExisting, adsetData.name],
    );

    useEffect(() => {
        let active = true;
        Promise.allSettled([
            getPages(selectedAdAccount.id, { refresh: retry > 0 }),
            facebookRequest(
                `/tracking-defaults?ad_account_id=${encodeURIComponent(selectedAdAccount.id)}`,
            ),
        ]).then((results) => {
            if (!active) return;
            const nextErrors = [];
            results.forEach((result, index) => {
                if (result.status === 'rejected') {
                    nextErrors.push(
                        `${['Facebook Pages', 'Tracking defaults'][index]}: ${result.reason.message}`,
                    );
                    return;
                }
                if (index === 0) setPages(result.value);
                if (index === 1 && result.value.urlParameters !== null)
                    setCreativeData((previous) =>
                        previous.urlParameters === defaultTrackingParameters
                            ? { ...previous, urlParameters: result.value.urlParameters }
                            : previous,
                    );
            });
            setLookupErrors(nextErrors);
            setLoading(false);
        });
        return () => {
            active = false;
        };
    }, [selectedAdAccount.id, retry, setCreativeData]);

    useEffect(() => {
        if (loading) return;
        let active = true;
        getInstagramAccounts(selectedAdAccount.id, {
            pageId: creativeData.pageId || '',
            refresh: igRetry > 0,
        })
            .then((result) => {
                if (!active) return;
                const mapped = (Array.isArray(result) ? result : []).map((account) => {
                    const handle = account.username
                        ? account.username.startsWith('@')
                            ? account.username
                            : `@${account.username}`
                        : account.name || account.id;
                    return {
                        id: account.id,
                        name: account.is_page_account ? `${handle} (Page Instagram)` : handle,
                    };
                });
                setInstagram(mapped);
                setIgError('');
                const validIds = new Set(mapped.map((item) => item.id));
                setCreativeData((previous) =>
                    previous.instagramId && !validIds.has(previous.instagramId)
                        ? { ...previous, instagramId: null }
                        : previous,
                );
                setIgLoading(false);
            })
            .catch((error) => {
                if (!active) return;
                setIgError(error.message || 'Failed to load Instagram accounts.');
                setIgLoading(false);
            });
        return () => {
            active = false;
        };
    }, [selectedAdAccount.id, creativeData.pageId, loading, igRetry, setCreativeData]);

    useEffect(() => {
        if (adsetData.name)
            setCreativeData((previous) =>
                previous.creativeName ? previous : { ...previous, creativeName: adsetData.name },
            );
    }, [adsetData.name, setCreativeData]);

    const switchMode = (nextMode) => {
        if (nextMode !== 'single' && adsetData.isExisting) return;
        setErrors([]);
        if (nextMode === 'manual') setExpandedGroupId(null);
        setCreativeData((previous) => {
            const currentCreatives = previous.creatives || [];
            if (nextMode === 'single') {
                return { ...previous, groupMode: 'single' };
            }
            if (nextMode === 'split_even') {
                const splitBy = previous.splitBy || 'count';
                const splitValue = previous.splitValue || 2;
                const mult = Math.max(
                    1,
                    (previous.headlines || []).filter((t) => t.trim()).length *
                        (previous.bodies || []).filter((t) => t.trim()).length,
                );
                return {
                    ...previous,
                    groupMode: 'split_even',
                    splitBy,
                    splitValue,
                    adGroups: splitCreativesEvenly(currentCreatives, {
                        splitBy,
                        splitValue,
                        baseName: adsetData.name || previous.creativeName || '',
                        copyMultiplier: mult,
                        previousGroups: previous.adGroups || [],
                    }),
                };
            }
            if (nextMode === 'split_smart') {
                return {
                    ...previous,
                    groupMode: 'split_smart',
                    splitBy: previous.splitBy || 'count',
                    splitValue: previous.splitValue || 2,
                };
            }
            // Manual mode: preserve split groups with their assigned creatives & shared copy,
            // or seed a first group from the existing single-mode draft.
            const existingGroups = previous.adGroups || [];
            let manualGroups;
            if (previous.groupMode === 'manual' && existingGroups.length) {
                manualGroups = existingGroups;
            } else if (
                ['split_even', 'split_smart'].includes(previous.groupMode) &&
                existingGroups.length
            ) {
                const byId = new Map(currentCreatives.map((item) => [item.id, item]));
                manualGroups = existingGroups.map((group, index) =>
                    createAdGroup({
                        id: group.id,
                        name: group.name || formatDefaultGroupName(baseAdSetName, index + 1),
                        dailyBudget: group.dailyBudget || '',
                        rationale: group.rationale || '',
                        creatives: (group.creativeIds || [])
                            .map((id) => byId.get(id))
                            .filter(Boolean),
                        bodies: previous.bodies?.length ? [...previous.bodies] : [''],
                        headlines: previous.headlines?.length ? [...previous.headlines] : [''],
                        description: previous.description || '',
                    }),
                );
            } else {
                const seeded = createAdGroup({
                    name: formatDefaultGroupName(baseAdSetName, 1),
                    creatives: [...currentCreatives],
                    bodies: previous.bodies?.length ? [...previous.bodies] : [''],
                    headlines: previous.headlines?.length ? [...previous.headlines] : [''],
                    description: previous.description || '',
                });
                manualGroups = [seeded];
            }
            return {
                ...previous,
                groupMode: 'manual',
                adGroups: manualGroups,
            };
        });
    };

    const updateSplitSetting = (field, rawValue) => {
        setCreativeData((previous) => {
            const nextSplitBy = field === 'splitBy' ? rawValue : previous.splitBy || 'count';
            const nextSplitValue =
                field === 'splitValue'
                    ? Math.max(1, Math.min(200, parseInt(rawValue, 10) || 1))
                    : previous.splitValue || 2;
            const next = {
                ...previous,
                splitBy: nextSplitBy,
                splitValue: nextSplitValue,
            };
            if (previous.groupMode === 'split_even') {
                const mult = Math.max(
                    1,
                    (previous.headlines || []).filter((t) => t.trim()).length *
                        (previous.bodies || []).filter((t) => t.trim()).length,
                );
                next.adGroups = splitCreativesEvenly(previous.creatives || [], {
                    splitBy: nextSplitBy,
                    splitValue: nextSplitValue,
                    baseName: adsetData.name || previous.creativeName || '',
                    copyMultiplier: mult,
                    previousGroups: previous.adGroups || [],
                });
            }
            return next;
        });
    };

    const resetEvenSplit = () => {
        setCreativeData((previous) => ({
            ...previous,
            adGroups: splitCreativesEvenly(previous.creatives || [], {
                splitBy: previous.splitBy || 'count',
                splitValue: previous.splitValue || 2,
                baseName: adsetData.name || previous.creativeName || '',
                copyMultiplier,
                previousGroups: previous.adGroups || [],
            }),
        }));
    };

    const runSmartSplit = async () => {
        const list = creativeData.creatives || [];
        if (list.length < 2) {
            showError('Select or upload at least 2 creatives before running Smart AI Split.');
            return;
        }
        if (list.some((item) => item.needsUpload || item.asset?.analysis_status !== 'ready')) {
            showError('Wait for creative metadata analysis to finish before running Smart AI Split.');
            return;
        }
        setSmartSplitting(true);
        setErrors([]);
        try {
            const safeValue = Math.max(1, Math.floor(Number(creativeData.splitValue) || 2));
            const request = {
                creativeIds: list.map((item) => item.creativeAssetId || item.id),
                baseName: baseAdSetName,
            };
            if (smartSplitMode === 'count') {
                request.groupCount = Math.max(2, Math.min(list.length, safeValue));
            } else if (smartSplitMode === 'per_group') {
                request.maxPerGroup = Math.max(1, Math.floor(safeValue / copyMultiplier));
            }
            const response = await suggestCreativeGroups(request);
            const assetToCreativeId = new Map(
                list.map((item) => [item.creativeAssetId || item.id, item.id]),
            );
            const nextGroups = (response.groups || []).map((suggestion, index) =>
                createAdGroup({
                    name:
                        suggestion.name ||
                        formatDefaultGroupName(baseAdSetName, index + 1),
                    rationale: suggestion.rationale || '',
                    creativeIds: (suggestion.creative_ids || [])
                        .map((id) => assetToCreativeId.get(id) || id)
                        .filter(Boolean),
                }),
            );
            update('adGroups', nextGroups);
            showSuccess(`Split ${list.length} creatives into ${nextGroups.length} smart ad groups`);
        } catch (failure) {
            showError(failure.message || 'Smart AI Split failed.');
        } finally {
            setSmartSplitting(false);
        }
    };

    const updateGroup = (groupId, updater) => {
        setCreativeData((previous) => ({
            ...previous,
            adGroups: (previous.adGroups || []).map((group) =>
                group.id === groupId
                    ? typeof updater === 'function'
                        ? updater(group)
                        : { ...group, ...updater }
                    : group,
            ),
        }));
    };

    const addManualGroup = () => {
        const nextIndex = (creativeData.adGroups || []).length + 1;
        const created = createAdGroup({
            name: formatDefaultGroupName(baseAdSetName, nextIndex),
        });
        setCreativeData((previous) => ({
            ...previous,
            adGroups: [...(previous.adGroups || []), created],
        }));
        setExpandedGroupId(created.id);
    };

    const cloneManualGroup = (sourceGroup) => {
        const groups = creativeData.adGroups || [];
        const cloned = cloneAdGroupWithoutMedia(sourceGroup, groups, baseAdSetName);
        const sourceIndex = groups.findIndex((item) => item.id === sourceGroup.id);
        const nextGroups = [...groups];
        nextGroups.splice(sourceIndex + 1, 0, cloned);
        update('adGroups', nextGroups);
        setExpandedGroupId(cloned.id);
        showSuccess(`Cloned copy into "${cloned.name}" — ready for media upload`);
    };

    const removeGroup = (groupId) => {
        setCreativeData((previous) => ({
            ...previous,
            adGroups: (previous.adGroups || []).filter((group) => group.id !== groupId),
        }));
        if (expandedGroupId === groupId) setExpandedGroupId(null);
    };

    const moveCreative = (creativeId, fromGroupId, toGroupId) => {
        setCreativeData((previous) => ({
            ...previous,
            adGroups: moveCreativeBetweenGroups(
                previous.adGroups || [],
                creativeId,
                fromGroupId,
                toGroupId,
            ),
        }));
    };

    const resolvedGroups = resolveAdGroups(state);
    const allSelectedCreatives =
        groupMode === 'manual'
            ? (creativeData.adGroups || []).flatMap((group) => group.creatives || [])
            : creativeData.creatives || [];

    const totalAdsCount = resolvedGroups.reduce(
        (sum, group) =>
            sum +
            (group.creatives || []).length *
                (group.headlines || []).filter((text) => text.trim()).length *
                (group.bodies || []).filter((text) => text.trim()).length,
        0,
    );

    const assignedSplitIds = new Set(
        (creativeData.adGroups || []).flatMap((group) => group.creativeIds || []),
    );
    const hasUnassignedCreatives =
        ['split_even', 'split_smart'].includes(groupMode) &&
        (creativeData.creatives || []).length > 0 &&
        (creativeData.adGroups || []).length > 0 &&
        (creativeData.creatives || []).some((item) => !assignedSplitIds.has(item.id));

    const next = () => {
        const found = validateWizard(state, 4);
        if (
            creativeBusy ||
            smartSplitting ||
            allSelectedCreatives.some(
                (item) => item.needsUpload || item.asset?.analysis_status !== 'ready',
            )
        ) {
            found.push({
                field:
                    groupMode === 'manual' ? 'creativeData.adGroups' : 'creativeData.creatives',
                message: 'Select saved creative and complete metadata analysis before continuing.',
            });
        }
        setErrors(found);
        if (found.length) {
            document.getElementById(found[0].field)?.focus();
            return;
        }
        onNext();
    };

    const invalid = (field) => errors.some((error) => error.field === `creativeData.${field}`);
    const creativeById = new Map((creativeData.creatives || []).map((item) => [item.id, item]));
    const multiGroup = isMultiGroupMode(creativeData, adsetData);

    return (
        <div>
            <h2 className="text-2xl font-bold mb-2">Ad Creative & Ad Groups</h2>
            <p className="text-secondary mb-6">
                Upload creatives into one ad set, split a batch evenly or with AI, or build ad
                groups one by one and clone copy across them.
            </p>
            <ValidationErrors errors={errors} />
            {(lookupErrors.length > 0 || igError) && (
                <div role="alert" className="text-danger text-sm mb-4">
                    {lookupErrors.map((error) => (
                        <p key={error}>{error}</p>
                    ))}
                    {igError && <p>Instagram accounts: {igError}</p>}
                    <button
                        type="button"
                        onClick={() => {
                            setLoading(true);
                            setLookupErrors([]);
                            setIgError('');
                            setRetry((value) => value + 1);
                            setIgRetry((value) => value + 1);
                        }}
                        className="underline"
                    >
                        Retry loading accounts
                    </button>
                </div>
            )}
            <div className="space-y-6">
                <div className="grid sm:grid-cols-2 gap-4">
                    <div>
                        <SearchableSelect
                            label="Facebook Page"
                            value={creativeData.pageId}
                            options={pages}
                            onChange={(id) => {
                                setIgLoading(true);
                                setIgError('');
                                update('pageId', id);
                            }}
                            loading={loading}
                            required
                            error={
                                errors.find((error) => error.field === 'creativeData.pageId')
                                    ?.message
                            }
                            placeholder="Search Facebook Pages..."
                        />
                        {!loading && (
                            <button
                                type="button"
                                onClick={() => {
                                    setLoading(true);
                                    setLookupErrors([]);
                                    setRetry((value) => value + 1);
                                }}
                                className="mt-1 text-xs text-muted hover:text-primary underline"
                            >
                                Refresh pages ({pages.length})
                            </button>
                        )}
                    </div>
                    <div>
                        <SearchableSelect
                            label="Instagram account"
                            value={creativeData.instagramId || ''}
                            options={[
                                { id: '', name: 'Use Facebook Page (default)' },
                                ...instagram,
                            ]}
                            onChange={(id) => update('instagramId', id || null)}
                            loading={loading || igLoading}
                            preserveOrder
                            error={
                                errors.find((error) => error.field === 'creativeData.instagramId')
                                    ?.message || igError
                            }
                            placeholder="Search Instagram accounts..."
                        />
                        {!loading && !igLoading && (
                            <button
                                type="button"
                                onClick={() => {
                                    setIgLoading(true);
                                    setIgError('');
                                    setIgRetry((value) => value + 1);
                                }}
                                className="mt-1 text-xs text-muted hover:text-primary underline"
                            >
                                Refresh Instagram ({instagram.length})
                            </button>
                        )}
                    </div>
                </div>

                <section aria-label="Ad group setup mode" className="space-y-3">
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                        <h3 className="font-semibold text-primary">Ad Group Setup</h3>
                        {adsetData.isExisting && (
                            <p className="text-xs text-muted">
                                Using an existing Meta ad set — switch Step 3 to &ldquo;Create New
                                Ad Set&rdquo; to split or add multiple ad groups.
                            </p>
                        )}
                    </div>
                    <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-3">
                        {MODE_OPTIONS.map((option) => {
                            const Icon = option.icon;
                            const active = groupMode === option.id;
                            const disabled = option.id !== 'single' && adsetData.isExisting;
                            return (
                                <button
                                    key={option.id}
                                    type="button"
                                    disabled={disabled}
                                    aria-pressed={active}
                                    onClick={() => switchMode(option.id)}
                                    className={`text-left p-3.5 rounded-xl border transition-colors disabled:opacity-45 disabled:cursor-not-allowed ${
                                        active
                                            ? 'border-amber-600 bg-brand-soft ring-1 ring-amber-600'
                                            : 'border-line bg-surface hover:border-amber-500'
                                    }`}
                                >
                                    <div className="flex items-center gap-2 font-medium text-sm text-primary">
                                        <Icon size={16} className="text-brand-ink shrink-0" />
                                        <span>{option.title}</span>
                                    </div>
                                    <p className="text-xs text-secondary mt-1">{option.subtitle}</p>
                                </button>
                            );
                        })}
                    </div>
                </section>

                {groupMode === 'single' && (
                    <>
                        <div>
                            <label
                                htmlFor="creativeData.creativeName"
                                className="block text-sm font-medium mb-2"
                            >
                                Creative Name *
                            </label>
                            <input
                                id="creativeData.creativeName"
                                aria-invalid={invalid('creativeName')}
                                className={inputClass}
                                value={creativeData.creativeName}
                                onChange={(event) => update('creativeName', event.target.value)}
                            />
                        </div>
                        <div id="creativeData.creatives" tabIndex={-1}>
                            <CreativePicker
                                selected={creativeData.creatives}
                                onChange={changeCreatives}
                                onBusyChange={setCreativeBusy}
                            />
                        </div>
                        <AdGroupCopyFields
                            bodies={creativeData.bodies}
                            headlines={creativeData.headlines}
                            description={creativeData.description}
                            onChange={update}
                            errors={errors}
                        />
                    </>
                )}

                {(groupMode === 'split_even' || groupMode === 'split_smart') && (
                    <div className="space-y-6">
                        <div id="creativeData.creatives" tabIndex={-1}>
                            <CreativePicker
                                selected={creativeData.creatives}
                                onChange={changeCreatives}
                                onBusyChange={setCreativeBusy}
                            />
                        </div>

                        <AdGroupCopyFields
                            bodies={creativeData.bodies}
                            headlines={creativeData.headlines}
                            description={creativeData.description}
                            onChange={update}
                            errors={errors}
                        />

                        <section
                            id="creativeData.adGroups"
                            tabIndex={-1}
                            aria-label="Split configuration"
                            className="border border-line rounded-xl p-4 sm:p-5 bg-subtle space-y-4"
                        >
                            {groupMode === 'split_even' ? (
                                <>
                                    <div className="flex flex-wrap items-center justify-between gap-3">
                                        <div>
                                            <h3 className="font-semibold text-primary">
                                                Even Split Settings
                                            </h3>
                                            <p className="text-xs text-secondary">
                                                Split your uploaded creatives into equal ad sets by
                                                total group count or max ads per group.
                                            </p>
                                        </div>
                                        {(creativeData.creatives || []).length > 0 && (
                                            <button
                                                type="button"
                                                onClick={resetEvenSplit}
                                                className="text-xs underline text-brand-ink"
                                            >
                                                Re-split evenly
                                            </button>
                                        )}
                                    </div>
                                    <div className="grid sm:grid-cols-2 gap-4 items-end">
                                        <div>
                                            <span className="block text-xs font-medium text-secondary mb-2">
                                                Split method
                                            </span>
                                            <div className="flex gap-2">
                                                <button
                                                    type="button"
                                                    aria-pressed={
                                                        (creativeData.splitBy || 'count') ===
                                                        'count'
                                                    }
                                                    onClick={() =>
                                                        updateSplitSetting('splitBy', 'count')
                                                    }
                                                    className={`flex-1 px-3 py-2 text-sm rounded-lg border ${
                                                        (creativeData.splitBy || 'count') ===
                                                        'count'
                                                            ? 'border-amber-600 bg-brand-soft font-medium'
                                                            : 'border-line bg-surface'
                                                    }`}
                                                >
                                                    Number of ad groups
                                                </button>
                                                <button
                                                    type="button"
                                                    aria-pressed={
                                                        creativeData.splitBy === 'per_group'
                                                    }
                                                    onClick={() =>
                                                        updateSplitSetting('splitBy', 'per_group')
                                                    }
                                                    className={`flex-1 px-3 py-2 text-sm rounded-lg border ${
                                                        creativeData.splitBy === 'per_group'
                                                            ? 'border-amber-600 bg-brand-soft font-medium'
                                                            : 'border-line bg-surface'
                                                    }`}
                                                >
                                                    Ads per ad group
                                                </button>
                                            </div>
                                        </div>
                                        <div>
                                            <label
                                                htmlFor="splitValue"
                                                className="block text-xs font-medium text-secondary mb-2"
                                            >
                                                {creativeData.splitBy === 'per_group'
                                                    ? 'Max ads per ad group'
                                                    : 'Number of ad groups'}
                                            </label>
                                            <input
                                                id="splitValue"
                                                type="number"
                                                min="1"
                                                max="200"
                                                className={inputClass}
                                                value={creativeData.splitValue || 2}
                                                onChange={(event) =>
                                                    updateSplitSetting(
                                                        'splitValue',
                                                        event.target.value,
                                                    )
                                                }
                                            />
                                        </div>
                                    </div>
                                </>
                            ) : (
                                <>
                                    <div>
                                        <h3 className="font-semibold text-primary flex items-center gap-2">
                                            <Sparkles size={16} className="text-brand-ink" />
                                            Smart AI Split
                                        </h3>
                                        <p className="text-xs text-secondary mt-1">
                                            AI reviews each creative&apos;s visual style, messaging
                                            angle, and format to group similar ads into cohesive ad
                                            sets.
                                        </p>
                                    </div>
                                    <div className="grid sm:grid-cols-3 gap-3 items-end">
                                        <div className="sm:col-span-2">
                                            <span className="block text-xs font-medium text-secondary mb-2">
                                                Group sizing
                                            </span>
                                            <div className="flex flex-wrap gap-2">
                                                {[
                                                    ['count', 'Target ad groups'],
                                                    ['per_group', 'Max ads per group'],
                                                    ['auto', 'Let AI decide'],
                                                ].map(([value, label]) => (
                                                    <button
                                                        key={value}
                                                        type="button"
                                                        aria-pressed={smartSplitMode === value}
                                                        onClick={() => setSmartSplitMode(value)}
                                                        className={`px-3 py-2 text-sm rounded-lg border ${
                                                            smartSplitMode === value
                                                                ? 'border-amber-600 bg-brand-soft font-medium'
                                                                : 'border-line bg-surface'
                                                        }`}
                                                    >
                                                        {label}
                                                    </button>
                                                ))}
                                            </div>
                                        </div>
                                        {smartSplitMode !== 'auto' && (
                                            <div>
                                                <label
                                                    htmlFor="smartSplitValue"
                                                    className="block text-xs font-medium text-secondary mb-2"
                                                >
                                                    {smartSplitMode === 'per_group'
                                                        ? 'Max ads per group'
                                                        : 'Target ad groups'}
                                                </label>
                                                <input
                                                    id="smartSplitValue"
                                                    type="number"
                                                    min={smartSplitMode === 'count' ? '2' : '1'}
                                                    max="50"
                                                    className={inputClass}
                                                    value={creativeData.splitValue || 2}
                                                    onChange={(event) =>
                                                        updateSplitSetting(
                                                            'splitValue',
                                                            event.target.value,
                                                        )
                                                    }
                                                />
                                            </div>
                                        )}
                                    </div>
                                    <div className="flex flex-wrap items-center gap-3">
                                        <button
                                            type="button"
                                            disabled={
                                                smartSplitting ||
                                                creativeBusy ||
                                                (creativeData.creatives || []).length < 2
                                            }
                                            onClick={runSmartSplit}
                                            className="inline-flex items-center gap-2 px-4 py-2.5 bg-brand text-white rounded-lg text-sm font-medium disabled:opacity-40"
                                        >
                                            {smartSplitting ? (
                                                <>
                                                    <Loader size={16} className="animate-spin" />
                                                    Grouping similar creatives…
                                                </>
                                            ) : (
                                                <>
                                                    <Sparkles size={16} />
                                                    Split with AI
                                                </>
                                            )}
                                        </button>
                                        {(creativeData.creatives || []).length < 2 && (
                                            <span className="text-xs text-muted">
                                                Upload or select at least 2 creatives to run Smart
                                                AI Split.
                                            </span>
                                        )}
                                    </div>
                                </>
                            )}

                            {hasUnassignedCreatives && (
                                <p
                                    role="status"
                                    className="text-xs text-brand-ink bg-brand-soft border border-brand-line rounded-lg px-3 py-2"
                                >
                                    New creatives were added since your last split. Run{' '}
                                    {groupMode === 'split_smart' ? 'Split with AI' : 'Re-split evenly'}{' '}
                                    to assign them.
                                </p>
                            )}

                            {(creativeData.adGroups || []).length > 0 && (
                                <div className="space-y-3 pt-2 border-t border-line">
                                    <div className="flex flex-wrap items-center justify-between gap-2">
                                        <h4 className="text-sm font-semibold text-primary">
                                            Ad Groups ({creativeData.adGroups.length})
                                        </h4>
                                        <button
                                            type="button"
                                            onClick={() => switchMode('manual')}
                                            className="text-xs underline text-brand-ink"
                                        >
                                            Customize copy per group
                                        </button>
                                    </div>
                                    {creativeData.adGroups.map((group, groupIndex) => {
                                        const groupCreatives = (group.creativeIds || [])
                                            .map((id) => creativeById.get(id))
                                            .filter(Boolean);
                                        return (
                                            <div
                                                key={group.id}
                                                className="border border-line rounded-lg bg-surface p-4 space-y-3"
                                            >
                                                <div className="grid sm:grid-cols-3 gap-3 items-end">
                                                    <div className={isABO ? 'sm:col-span-2' : 'sm:col-span-3'}>
                                                        <label
                                                            htmlFor={`creativeData.adGroups.${group.id}.name`}
                                                            className="block text-xs font-medium text-secondary mb-1"
                                                        >
                                                            Ad Group {groupIndex + 1} Name *
                                                        </label>
                                                        <input
                                                            id={`creativeData.adGroups.${group.id}.name`}
                                                            className={inputClass}
                                                            value={group.name}
                                                            onChange={(event) =>
                                                                updateGroup(group.id, {
                                                                    name: event.target.value,
                                                                })
                                                            }
                                                        />
                                                    </div>
                                                    {isABO && (
                                                        <div>
                                                            <label
                                                                htmlFor={`creativeData.adGroups.${group.id}.dailyBudget`}
                                                                className="block text-xs font-medium text-secondary mb-1"
                                                            >
                                                                Daily Budget ({currency})
                                                            </label>
                                                            <input
                                                                id={`creativeData.adGroups.${group.id}.dailyBudget`}
                                                                type="number"
                                                                step="0.01"
                                                                placeholder={`Default: ${adsetData.dailyBudget || '—'}`}
                                                                className={inputClass}
                                                                value={group.dailyBudget || ''}
                                                                onChange={(event) =>
                                                                    updateGroup(group.id, {
                                                                        dailyBudget:
                                                                            event.target.value,
                                                                    })
                                                                }
                                                            />
                                                        </div>
                                                    )}
                                                </div>
                                                <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
                                                    <span>
                                                        {groupCreatives.length} creative
                                                        {groupCreatives.length === 1 ? '' : 's'} ·{' '}
                                                        {groupCreatives.length * copyMultiplier} ad
                                                        {groupCreatives.length * copyMultiplier ===
                                                        1
                                                            ? ''
                                                            : 's'}
                                                    </span>
                                                    {creativeData.adGroups.length > 1 &&
                                                        groupCreatives.length === 0 && (
                                                            <button
                                                                type="button"
                                                                onClick={() => removeGroup(group.id)}
                                                                className="text-danger underline"
                                                            >
                                                                Remove empty group
                                                            </button>
                                                        )}
                                                </div>
                                                {group.rationale && (
                                                    <p className="text-xs text-secondary bg-brand-soft/60 border border-brand-line/60 rounded px-2.5 py-1.5">
                                                        {group.rationale}
                                                    </p>
                                                )}
                                                {groupCreatives.length > 0 && (
                                                    <div className="grid sm:grid-cols-2 gap-2">
                                                        {groupCreatives.map((item) => (
                                                            <div
                                                                key={item.id}
                                                                className="flex items-center gap-2.5 border border-line rounded-lg p-2 bg-canvas"
                                                            >
                                                                {item.mediaType === 'video' ? (
                                                                    <video
                                                                        src={
                                                                            item.previewUrl ||
                                                                            item.videoUrl
                                                                        }
                                                                        muted
                                                                        preload="metadata"
                                                                        className="w-12 h-10 object-cover rounded shrink-0"
                                                                    />
                                                                ) : (
                                                                    <img
                                                                        src={
                                                                            item.previewUrl ||
                                                                            item.imageUrl
                                                                        }
                                                                        alt={item.name}
                                                                        className="w-12 h-10 object-cover rounded shrink-0"
                                                                    />
                                                                )}
                                                                <span className="text-xs font-medium truncate flex-1">
                                                                    {item.name}
                                                                </span>
                                                                {creativeData.adGroups.length >
                                                                    1 && (
                                                                    <select
                                                                        aria-label={`Move ${item.name} to another group`}
                                                                        className="text-xs border border-line-strong rounded px-2 py-1 bg-surface max-w-36"
                                                                        value={group.id}
                                                                        onChange={(event) =>
                                                                            moveCreative(
                                                                                item.id,
                                                                                group.id,
                                                                                event.target.value,
                                                                            )
                                                                        }
                                                                    >
                                                                        {creativeData.adGroups.map(
                                                                            (target, targetIdx) => (
                                                                                <option
                                                                                    key={target.id}
                                                                                    value={target.id}
                                                                                >
                                                                                    {target.name ||
                                                                                        `Group ${targetIdx + 1}`}
                                                                                </option>
                                                                            ),
                                                                        )}
                                                                    </select>
                                                                )}
                                                            </div>
                                                        ))}
                                                    </div>
                                                )}
                                            </div>
                                        );
                                    })}
                                </div>
                            )}
                        </section>
                    </div>
                )}

                {groupMode === 'manual' && (
                    <section
                        id="creativeData.adGroups"
                        tabIndex={-1}
                        aria-label="Manual ad groups"
                        className="space-y-4"
                    >
                        {(creativeData.adGroups || []).map((group, index) => {
                            const expanded =
                                expandedGroupId === null
                                    ? index === 0
                                    : expandedGroupId === group.id;
                            const groupAdCount =
                                (group.creatives || []).length *
                                (group.headlines || []).filter((text) => text.trim()).length *
                                (group.bodies || []).filter((text) => text.trim()).length;
                            return (
                                <div
                                    key={group.id}
                                    className="border border-line rounded-xl bg-surface overflow-hidden"
                                >
                                    <div className="flex flex-wrap items-center justify-between gap-3 p-4 bg-subtle border-b border-line">
                                        <button
                                            type="button"
                                            aria-expanded={expanded}
                                            onClick={() =>
                                                setExpandedGroupId(expanded ? '' : group.id)
                                            }
                                            className="flex items-center gap-2 text-left min-w-0 flex-1"
                                        >
                                            {expanded ? (
                                                <ChevronUp size={18} className="text-muted shrink-0" />
                                            ) : (
                                                <ChevronDown size={18} className="text-muted shrink-0" />
                                            )}
                                            <span className="font-semibold text-primary truncate">
                                                {group.name || `Ad Group ${index + 1}`}
                                            </span>
                                            <span className="text-xs text-muted shrink-0">
                                                {(group.creatives || []).length} media ·{' '}
                                                {groupAdCount} ad{groupAdCount === 1 ? '' : 's'}
                                            </span>
                                        </button>
                                        <div className="flex items-center gap-2">
                                            <button
                                                type="button"
                                                onClick={() => cloneManualGroup(group)}
                                                className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium border border-line-strong rounded-lg bg-surface hover:bg-brand-soft hover:border-amber-500 text-primary"
                                            >
                                                <Copy size={14} />
                                                Clone (keep copy)
                                            </button>
                                            {(creativeData.adGroups || []).length > 1 && (
                                                <button
                                                    type="button"
                                                    aria-label={`Remove ${group.name || `Ad Group ${index + 1}`}`}
                                                    onClick={() => removeGroup(group.id)}
                                                    className="p-1.5 text-danger hover:bg-danger-soft rounded-lg"
                                                >
                                                    <Trash2 size={16} />
                                                </button>
                                            )}
                                        </div>
                                    </div>
                                    {expanded && (
                                        <div className="p-4 sm:p-5 space-y-5">
                                            <div className="grid sm:grid-cols-3 gap-4 items-end">
                                                <div className={isABO ? 'sm:col-span-2' : 'sm:col-span-3'}>
                                                    <label
                                                        htmlFor={`creativeData.adGroups.${group.id}.name`}
                                                        className="block text-sm font-medium mb-2"
                                                    >
                                                        Ad Group Name *
                                                    </label>
                                                    <input
                                                        id={`creativeData.adGroups.${group.id}.name`}
                                                        className={inputClass}
                                                        value={group.name}
                                                        onChange={(event) =>
                                                            updateGroup(group.id, {
                                                                name: event.target.value,
                                                            })
                                                        }
                                                    />
                                                </div>
                                                {isABO && (
                                                    <div>
                                                        <label
                                                            htmlFor={`creativeData.adGroups.${group.id}.dailyBudget`}
                                                            className="block text-sm font-medium mb-2"
                                                        >
                                                            Daily Budget ({currency})
                                                        </label>
                                                        <input
                                                            id={`creativeData.adGroups.${group.id}.dailyBudget`}
                                                            type="number"
                                                            step="0.01"
                                                            placeholder={`Default: ${adsetData.dailyBudget || '—'}`}
                                                            className={inputClass}
                                                            value={group.dailyBudget || ''}
                                                            onChange={(event) =>
                                                                updateGroup(group.id, {
                                                                    dailyBudget: event.target.value,
                                                                })
                                                            }
                                                        />
                                                    </div>
                                                )}
                                            </div>
                                            <div
                                                id={`creativeData.adGroups.${group.id}.creatives`}
                                                tabIndex={-1}
                                            >
                                                <CreativePicker
                                                    selected={group.creatives || []}
                                                    onChange={(change) =>
                                                        updateGroup(group.id, (prev) => ({
                                                            ...prev,
                                                            creatives: change(prev.creatives || []),
                                                        }))
                                                    }
                                                    onBusyChange={setCreativeBusy}
                                                />
                                            </div>
                                            <AdGroupCopyFields
                                                bodies={group.bodies || ['']}
                                                headlines={group.headlines || ['']}
                                                description={group.description || ''}
                                                onChange={(field, value) =>
                                                    updateGroup(group.id, { [field]: value })
                                                }
                                                idPrefix={`creativeData.adGroups.${group.id}`}
                                                errors={errors}
                                            />
                                        </div>
                                    )}
                                </div>
                            );
                        })}
                        <button
                            type="button"
                            onClick={addManualGroup}
                            className="inline-flex items-center gap-2 px-4 py-2.5 border border-dashed border-amber-600 text-brand-ink bg-brand-soft/50 hover:bg-brand-soft rounded-xl text-sm font-medium"
                        >
                            <Plus size={16} />
                            Add Ad Group
                        </button>
                    </section>
                )}

                <p className="bg-brand-soft border border-brand-line p-4 rounded-lg font-medium">
                    {multiGroup ? (
                        <>
                            {totalAdsCount} ad{totalAdsCount === 1 ? '' : 's'} will be created
                            across {resolvedGroups.length} ad set
                            {resolvedGroups.length === 1 ? '' : 's'}.
                        </>
                    ) : (
                        <>
                            {totalAdsCount} ads will be created ({creativeData.creatives.length}{' '}
                            media ×{' '}
                            {creativeData.headlines.filter((text) => text.trim()).length} headlines
                            × {creativeData.bodies.filter((text) => text.trim()).length} primary
                            texts).
                        </>
                    )}
                </p>

                <div>
                    <label htmlFor="creativeData.cta" className="block text-sm font-medium mb-2">
                        Call to Action
                    </label>
                    <select
                        id="creativeData.cta"
                        value={creativeData.cta}
                        onChange={(event) => update('cta', event.target.value)}
                        className={inputClass}
                    >
                        {CTA_OPTIONS.map((cta) => (
                            <option key={cta} value={cta}>
                                {cta.replaceAll('_', ' ')}
                            </option>
                        ))}
                    </select>
                </div>
                <div>
                    <label
                        htmlFor="creativeData.websiteUrl"
                        className="block text-sm font-medium mb-2"
                    >
                        Website URL (Landing Page) *
                    </label>
                    <input
                        id="creativeData.websiteUrl"
                        type="url"
                        aria-invalid={invalid('websiteUrl')}
                        value={creativeData.websiteUrl}
                        onChange={(event) => update('websiteUrl', event.target.value)}
                        placeholder="https://yourwebsite.com/landing"
                        className={`${inputClass} ${invalid('websiteUrl') ? 'border-red-500' : ''}`}
                    />
                </div>
                <TrackingParameters
                    value={creativeData.urlParameters || ''}
                    onChange={(value) => update('urlParameters', value)}
                    accountId={selectedAdAccount.id}
                />
            </div>
            <div className="mt-8 flex justify-between">
                <button onClick={onBack} className="px-6 py-3 text-secondary">
                    Back
                </button>
                <button
                    onClick={next}
                    className="flex items-center gap-2 px-6 py-3 bg-brand text-white rounded-lg"
                >
                    Next Step <ChevronRight size={20} />
                </button>
            </div>
        </div>
    );
}
