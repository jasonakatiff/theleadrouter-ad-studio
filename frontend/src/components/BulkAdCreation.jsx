import { useEffect, useState } from 'react';
import { ChevronRight, Trash2 } from 'lucide-react';
import { useCampaign } from '../context/CampaignContext';
import {
    buildAdVariants,
    isMultiGroupMode,
    resolveAdGroups,
    validateWizard,
} from '../lib/campaignWizard';
import { ValidationErrors } from './ValidationErrors';

export default function BulkAdCreation({ onNext, onBack }) {
    const {
        state,
        setState,
        campaignData,
        adsetData,
        creativeData,
        adsData,
        setAdsData,
        selectedAdAccount,
    } = useCampaign();
    const [errors, setErrors] = useState([]);
    const multiGroup = isMultiGroupMode(creativeData, adsetData);
    const resolvedGroups = resolveAdGroups(state);
    const source = JSON.stringify([
        creativeData.groupMode || 'single',
        !!adsetData.isExisting,
        resolvedGroups.map((group) => ({
            id: group.id,
            name: group.name,
            creatives: (group.creatives || []).map(({ id, name }) => ({ id, name })),
            headlines: group.headlines,
            bodies: group.bodies,
        })),
    ]);

    useEffect(() => {
        setState((previous) =>
            previous.adsSource === source
                ? previous
                : {
                      ...previous,
                      adsData: buildAdVariants(
                          previous.creativeData,
                          previous.adsData,
                          previous.adsetData,
                      ),
                      adsSource: source,
                  },
        );
    }, [source, setState]);

    const next = () => {
        const found = validateWizard(state, 5);
        setErrors(found);
        if (!found.length) onNext();
    };

    const renderAdRow = (ad, index, group) => {
        const creative = (group.creatives || []).find((item) => item.id === ad.creativeId);
        return (
            <div
                key={ad.id}
                className="flex items-start gap-3 border border-line rounded-lg p-3 bg-surface"
            >
                {creative?.mediaType === 'video' ? (
                    <video
                        src={creative.previewUrl || creative.videoUrl}
                        className="w-16 h-16 object-cover rounded"
                    />
                ) : (
                    <img
                        src={creative?.previewUrl || creative?.imageUrl}
                        alt={creative?.name || 'Ad media'}
                        className="w-16 h-16 object-cover rounded"
                    />
                )}
                <div className="flex-1 min-w-0">
                    <label htmlFor={ad.id} className="block text-xs text-muted mb-1">
                        Ad {index + 1} name
                    </label>
                    <input
                        id={ad.id}
                        value={ad.name}
                        onChange={(event) =>
                            setAdsData((previous) =>
                                previous.map((item) =>
                                    item.id === ad.id ? { ...item, name: event.target.value } : item,
                                ),
                            )
                        }
                        className="w-full px-3 py-2 border border-line-strong rounded-lg focus:ring-2 focus:ring-amber-500"
                    />
                    <p className="text-sm mt-2 font-medium">{group.headlines?.[ad.headlineIndex]}</p>
                    <p className="text-xs text-muted line-clamp-2">
                        {group.bodies?.[ad.bodyIndex]}
                    </p>
                </div>
                <button
                    type="button"
                    aria-label={`Remove ad ${index + 1}`}
                    onClick={() =>
                        setAdsData((previous) => previous.filter((item) => item.id !== ad.id))
                    }
                    className="p-2 text-danger"
                >
                    <Trash2 size={18} />
                </button>
            </div>
        );
    };

    const currency = selectedAdAccount?.currency || 'USD';

    return (
        <div>
            <h2 className="text-2xl font-bold mb-2">Bulk Ads</h2>
            <p className="text-secondary mb-6">
                {multiGroup
                    ? `Review ${adsData.length} ads across ${resolvedGroups.length} ad sets. Edit names before they are used in attribution.`
                    : `Review the ${adsData.length} media × headline × primary text combinations. Edit names before they are used in attribution.`}
            </p>
            <ValidationErrors errors={errors} />
            {multiGroup ? (
                <div className="space-y-6">
                    {resolvedGroups.map((group) => {
                        const groupAds = adsData.filter((ad) => ad.adGroupId === group.id);
                        return (
                            <section
                                key={group.id}
                                className="border border-line rounded-xl p-4 bg-subtle space-y-3"
                            >
                                <div className="flex flex-wrap items-baseline justify-between gap-2">
                                    <div>
                                        <h3 className="font-semibold text-primary">
                                            {group.name || 'Unnamed Ad Group'}
                                        </h3>
                                        {group.rationale && (
                                            <p className="text-xs text-secondary mt-0.5">
                                                {group.rationale}
                                            </p>
                                        )}
                                    </div>
                                    <span className="text-xs text-muted">
                                        {groupAds.length} ad{groupAds.length === 1 ? '' : 's'}
                                        {campaignData.budgetType === 'ABO' && group.dailyBudget
                                            ? ` · ${group.dailyBudget} ${currency}/day`
                                            : ''}
                                    </span>
                                </div>
                                {groupAds.length === 0 ? (
                                    <p className="text-xs text-muted">
                                        No ads remaining in this group — it will be skipped at
                                        launch.
                                    </p>
                                ) : (
                                    <div className="space-y-3">
                                        {groupAds.map((ad, index) => renderAdRow(ad, index, group))}
                                    </div>
                                )}
                            </section>
                        );
                    })}
                </div>
            ) : (
                <div className="space-y-3">
                    {adsData.map((ad, index) => renderAdRow(ad, index, resolvedGroups[0]))}
                </div>
            )}
            <div className="mt-8 flex justify-between">
                <button onClick={onBack} className="px-6 py-3 text-secondary">
                    Back
                </button>
                <button
                    onClick={next}
                    className="flex items-center gap-2 px-6 py-3 bg-brand text-white rounded-lg"
                >
                    Review & Launch <ChevronRight size={20} />
                </button>
            </div>
        </div>
    );
}
