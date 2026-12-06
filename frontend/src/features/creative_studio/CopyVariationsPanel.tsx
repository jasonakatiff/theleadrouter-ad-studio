import React, { useEffect, useState } from 'react';
import { ChevronDown, ChevronLeft, ChevronRight, ChevronUp, Sparkles } from 'lucide-react';
import { useToast } from '../../context/ToastContext';
import { buildComprehensiveImagePrompt, regenerateCopyField } from './creativeStudioApi';
import type {
  AuthFetchFn,
  CopyFieldName,
  CopyVariation,
  GeneratedCopyPayload,
  ImageAdWizardData,
} from './types';

export interface CopyVariationsPanelProps {
  generatedCopy: GeneratedCopyPayload;
  wizardData: ImageAdWizardData;
  onBack: () => void;
  onRegenerate?: () => void;
  isRegenerating?: boolean;
  onProceed: (copy: CopyVariation) => void;
  customImagePrompt: string;
  setCustomImagePrompt: (prompt: string) => void;
  authFetch?: AuthFetchFn;
}

export function CopyVariationsPanel({
  generatedCopy,
  wizardData,
  onBack,
  onProceed,
  customImagePrompt,
  setCustomImagePrompt,
  authFetch,
}: CopyVariationsPanelProps) {
  const { showError } = useToast();
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [editedCopy, setEditedCopy] = useState<CopyVariation | null>(null);
  const [regeneratingField, setRegeneratingField] = useState<CopyFieldName | null>(
    null,
  );
  const [showPrompt, setShowPrompt] = useState(false);

  const fallbackCopy: CopyVariation = { headline: '', body: '', cta: '' };
  const currentCopy =
    editedCopy ?? generatedCopy.variations[selectedIndex] ?? fallbackCopy;

  useEffect(() => {
    if (!customImagePrompt) {
      setCustomImagePrompt(
        buildComprehensiveImagePrompt(wizardData, currentCopy),
      );
    }
    // Initialize default image prompt once when copy step mounts
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleEdit = (field: CopyFieldName, value: string) => {
    setEditedCopy({
      ...currentCopy,
      [field]: value,
    });
  };

  const handleRegenerateField = async (field: CopyFieldName) => {
    setRegeneratingField(field);
    try {
      const result = await regenerateCopyField(
        {
          field,
          currentValue: currentCopy[field],
          wizardData,
        },
        authFetch,
      );
      handleEdit(field, result.newValue);
    } catch (error) {
      const message =
        error instanceof Error ? error.message : 'Field regeneration failed.';
      showError(message);
    } finally {
      setRegeneratingField(null);
    }
  };

  const renderRegenerateButton = (field: CopyFieldName) => (
    <button
      type="button"
      onClick={() => void handleRegenerateField(field)}
      disabled={regeneratingField === field}
      className="ml-2 p-1 text-faint hover:text-brand-ink hover:bg-brand-soft rounded-full transition-colors"
      title="Regenerate this field"
    >
      <Sparkles
        size={14}
        className={regeneratingField === field ? 'animate-spin text-brand-ink' : ''}
      />
    </button>
  );

  return (
    <div>
      <h3 className="text-xl font-bold mb-2">Generated Ad Copy</h3>
      <p className="text-secondary mb-6">
        Select a variation and edit as needed. Generated{' '}
        {generatedCopy.variations.length} variations based on your template and
        brand.
      </p>

      <div className="flex gap-2 mb-6 overflow-x-auto pb-2">
        {generatedCopy.variations.map((_, index) => (
          <button
            key={index}
            type="button"
            onClick={() => {
              setSelectedIndex(index);
              setEditedCopy(null);
            }}
            className={`px-4 py-2 rounded-lg font-medium whitespace-nowrap transition-all ${
              selectedIndex === index
                ? 'bg-brand text-white'
                : 'bg-inset text-secondary hover:bg-soft'
            }`}
          >
            Variation {index + 1}
          </button>
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-secondary mb-2 flex items-center">
              Headline
              {renderRegenerateButton('headline')}
            </label>
            <input
              type="text"
              value={currentCopy.headline}
              onChange={(event) => handleEdit('headline', event.target.value)}
              className="w-full px-4 py-3 border border-line-strong rounded-lg focus:ring-2 focus:ring-amber-500 focus:border-transparent"
              placeholder="Enter headline"
            />
            <div className="text-xs text-muted mt-1">
              {currentCopy.headline.length} / 40 characters
            </div>
          </div>

          <div>
            <label className="block text-sm font-medium text-secondary mb-2 flex items-center">
              Body Copy
              {renderRegenerateButton('body')}
            </label>
            <textarea
              value={currentCopy.body}
              onChange={(event) => handleEdit('body', event.target.value)}
              rows={3}
              className="w-full px-4 py-3 border border-line-strong rounded-lg focus:ring-2 focus:ring-amber-500 focus:border-transparent"
              placeholder="Enter body copy"
            />
            <div className="text-xs text-muted mt-1">
              {currentCopy.body.length} / 125 characters (recommended)
            </div>
          </div>

          <div>
            <label className="block text-sm font-medium text-secondary mb-2 flex items-center">
              Call to Action
              {renderRegenerateButton('cta')}
            </label>
            <input
              type="text"
              value={currentCopy.cta}
              onChange={(event) => handleEdit('cta', event.target.value)}
              className="w-full px-4 py-3 border border-line-strong rounded-lg focus:ring-2 focus:ring-amber-500 focus:border-transparent"
              placeholder="Enter CTA"
            />
            <div className="text-xs text-muted mt-1">
              {currentCopy.cta.length} / 20 characters
            </div>
          </div>
        </div>

        <div>
          <div className="bg-brand-soft border-2 border-brand-line rounded-xl p-6">
            <div className="text-xs font-medium text-brand-ink mb-3">PREVIEW</div>
            <div className="bg-panel rounded-lg p-4 shadow-sm">
              <div className="font-bold text-lg text-foreground mb-2">
                {currentCopy.headline}
              </div>
              <div className="text-secondary text-sm mb-4">
                {currentCopy.body}
              </div>
              <button
                type="button"
                className="w-full bg-brand text-white font-medium py-2 px-4 rounded-lg"
              >
                {currentCopy.cta}
              </button>
            </div>
            <div className="mt-4 text-xs text-secondary space-y-1">
              <div>
                <strong>Brand:</strong> {wizardData.brand?.name || 'Unset'}
              </div>
              <div>
                <strong>Product:</strong> {wizardData.product?.name || 'Unset'}
              </div>
              <div>
                <strong>Template:</strong>{' '}
                {wizardData.template?.name || 'Custom'}
              </div>
            </div>
          </div>
        </div>
      </div>

      <div className="mt-8 bg-panel rounded-xl shadow-sm border border-line overflow-hidden">
        <button
          type="button"
          onClick={() => setShowPrompt(!showPrompt)}
          className="w-full p-4 bg-subtle border-b border-line flex items-center justify-between hover:bg-inset transition-colors"
        >
          <div className="flex items-center gap-2">
            <Sparkles className="text-brand-ink" size={18} />
            <h4 className="font-bold text-foreground text-sm">
              Custom Image Generation Prompt (Advanced)
            </h4>
          </div>
          {showPrompt ? (
            <ChevronUp size={18} className="text-muted" />
          ) : (
            <ChevronDown size={18} className="text-muted" />
          )}
        </button>

        {showPrompt && (
          <div className="p-4 animate-in slide-in-from-top-2 duration-200">
            <p className="text-xs text-secondary mb-3">
              <strong>Optional:</strong> Override the AI-generated prompt. Leave
              empty to automatically build a structured prompt from your brand,
              product, copy, and template details.
            </p>
            <textarea
              value={customImagePrompt}
              onChange={(event) => setCustomImagePrompt(event.target.value)}
              placeholder="Leave empty to auto-generate image prompt"
              className="w-full px-3 py-2 border border-line-strong rounded-lg focus:ring-2 focus:ring-amber-500 focus:border-transparent text-sm font-mono"
              rows={4}
            />
            <div className="flex items-center justify-between mt-2">
              <button
                type="button"
                onClick={() =>
                  setCustomImagePrompt(
                    buildComprehensiveImagePrompt(wizardData, currentCopy),
                  )
                }
                className="text-xs text-brand-ink font-medium"
              >
                ↺ Reset to Generated Prompt
              </button>
              <span className="text-xs text-muted">
                {customImagePrompt.length > 0
                  ? `${customImagePrompt.length} characters`
                  : '✨ Auto-generating structured prompt'}
              </span>
            </div>
          </div>
        )}
      </div>

      <div className="mt-6 flex items-center justify-between">
        <button
          type="button"
          onClick={onBack}
          className="flex items-center gap-2 px-6 py-3 bg-inset text-secondary rounded-lg hover:bg-soft font-medium transition-colors"
        >
          <ChevronLeft size={20} />
          Back to Review
        </button>
        <button
          type="button"
          onClick={() => onProceed(currentCopy)}
          className="flex items-center gap-2 px-6 py-3 bg-brand text-white rounded-lg hover:bg-brand-hover font-medium shadow-lg transition-colors"
        >
          Generate Image
          <ChevronRight size={20} />
        </button>
      </div>
    </div>
  );
}
