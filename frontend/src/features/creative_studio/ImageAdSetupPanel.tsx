import React, { useEffect, useRef, useState } from 'react';
import {
  Briefcase,
  Check,
  ChevronDown,
  ChevronRight,
  ChevronUp,
  FileText,
  Hash,
  Image,
  Package,
  Settings,
  Sparkles,
  Users,
  type LucideIcon,
} from 'lucide-react';
import ImageTemplateSelector from '../../components/ImageTemplateSelector';
import { LeadRouterBrief } from '../../components/LeadRouterDefault';
import StyleSelector from '../../components/StyleSelector';
import { IMAGE_SIZE_OPTIONS, buildDefaultCopyPrompt } from './creativeStudioApi';
import type {
  CampaignDetails,
  ImageAdWizardData,
  ImageModelId,
  ImageResolution,
  ImageSizeOption,
  TemplateSelection,
} from './types';

export interface TemplateOrStyleStepProps {
  templateMode: 'style' | 'template';
  onModeChange: (mode: 'style' | 'template') => void;
  onSelectTemplate: (template: TemplateSelection) => void;
}

export function TemplateOrStyleStep({
  templateMode,
  onModeChange,
  onSelectTemplate,
}: TemplateOrStyleStepProps) {
  return (
    <div>
      <h3 className="text-xl font-bold mb-4">Select a Template or Style</h3>
      <p className="text-secondary mb-6">
        Choose a proven ad style archetype or browse existing templates
      </p>

      <div className="flex gap-2 mb-6 bg-inset p-1 rounded-lg w-fit">
        <button
          type="button"
          onClick={() => onModeChange('style')}
          className={`px-6 py-2 rounded-md font-medium transition-all ${
            templateMode === 'style'
              ? 'bg-panel text-brand-ink shadow-sm'
              : 'text-secondary hover:text-foreground'
          }`}
        >
          <div className="flex items-center gap-2">
            <Sparkles size={18} />
            Browse Styles
          </div>
        </button>
        <button
          type="button"
          onClick={() => onModeChange('template')}
          className={`px-6 py-2 rounded-md font-medium transition-all ${
            templateMode === 'template'
              ? 'bg-panel text-brand-ink shadow-sm'
              : 'text-secondary hover:text-foreground'
          }`}
        >
          <div className="flex items-center gap-2">
            <Image size={18} />
            Browse Templates
          </div>
        </button>
      </div>

      {templateMode === 'style' ? (
        <StyleSelector
          onSelect={(style: Omit<TemplateSelection, 'type'>) =>
            onSelectTemplate({
              type: 'style',
              ...style,
            })
          }
        />
      ) : (
        <ImageTemplateSelector
          onSelect={(template: Omit<TemplateSelection, 'type'>) =>
            onSelectTemplate({
              type: 'template',
              ...template,
            })
          }
          onClose={() => undefined}
          embedded={true}
        />
      )}
    </div>
  );
}

export interface VariationCountStepProps {
  count: number;
  onChange: (count: number) => void;
}

export function VariationCountStep({ count, onChange }: VariationCountStepProps) {
  return (
    <div>
      <h3 className="text-xl font-bold mb-4">How Many Variations?</h3>
      <p className="text-secondary mb-6">
        Choose how many ad variations to generate (1-10)
      </p>

      <div className="max-w-md mx-auto">
        <div className="flex items-center gap-4 mb-6">
          <input
            type="range"
            min="1"
            max="10"
            value={count}
            onChange={(event) => onChange(Number.parseInt(event.target.value, 10))}
            className="flex-1 h-2 bg-soft rounded-lg appearance-none cursor-pointer accent-amber-600"
          />
          <div className="w-16 h-16 rounded-full bg-amber-600 text-white flex items-center justify-center text-2xl font-bold">
            {count}
          </div>
        </div>

        <div className="bg-brand-soft border border-brand-line rounded-lg p-4">
          <p className="text-sm text-brand-ink">
            <strong>Tip:</strong> More variations give you additional options to
            compare, with longer generation runtime.
          </p>
        </div>
      </div>
    </div>
  );
}

export interface ImageSizeStepProps {
  selectedSizes: ImageSizeOption[];
  onSelect: (sizes: ImageSizeOption[]) => void;
  resolution: ImageResolution;
  onResolutionChange: (resolution: ImageResolution) => void;
  model: ImageModelId;
  onModelChange: (model: ImageModelId) => void;
}

export function ImageSizeStep({
  selectedSizes = [],
  onSelect,
  resolution,
  onResolutionChange,
  model,
  onModelChange,
}: ImageSizeStepProps) {
  const [showAdvanced, setShowAdvanced] = useState(false);

  const toggleSize = (size: ImageSizeOption) => {
    if (size.required) return;
    const isSelected = selectedSizes.some((item) => item.name === size.name);
    if (isSelected) {
      onSelect(selectedSizes.filter((item) => item.name !== size.name));
    } else if (selectedSizes.length < 3) {
      onSelect([...selectedSizes, size]);
    }
  };

  return (
    <div>
      <h3 className="text-xl font-bold mb-4">Select Image Sizes & Quality</h3>
      <p className="text-secondary mb-2">
        Square is required. Select up to 2 additional sizes.
      </p>
      <p className="text-sm text-brand-ink font-medium mb-6">
        {selectedSizes.length} of 3 selected
      </p>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4 max-w-4xl mx-auto mb-8">
        {IMAGE_SIZE_OPTIONS.map((size) => {
          const isSelected = selectedSizes.some((item) => item.name === size.name);
          const isDisabled = !isSelected && selectedSizes.length >= 3;
          const isRequired = Boolean(size.required);

          return (
            <div
              key={size.name}
              onClick={() => !isDisabled && toggleSize(size)}
              className={`p-6 rounded-xl border-2 transition-all relative ${
                isRequired
                  ? 'border-amber-600 bg-brand-soft shadow-lg cursor-default'
                  : isSelected
                    ? 'border-amber-600 bg-brand-soft shadow-lg cursor-pointer'
                    : isDisabled
                      ? 'border-line opacity-50 cursor-not-allowed'
                      : 'border-line hover:border-brand-line hover:shadow-md cursor-pointer'
              }`}
            >
              {isRequired ? (
                <div className="absolute top-3 right-3 px-2 py-1 bg-amber-600 text-white text-xs font-bold rounded">
                  REQUIRED
                </div>
              ) : (
                <div
                  className={`absolute top-3 right-3 w-6 h-6 rounded border-2 flex items-center justify-center transition-colors ${
                    isSelected
                      ? 'bg-amber-600 border-amber-600'
                      : 'bg-panel border-line-strong'
                  }`}
                >
                  {isSelected && <Check size={14} className="text-white" />}
                </div>
              )}

              <div className="text-4xl mb-3 text-center">{size.icon}</div>
              <h4 className="font-bold text-foreground mb-2 text-center">
                {size.name}
              </h4>
              <p className="text-sm text-secondary mb-3 text-center">
                {size.description}
              </p>
              <div className="bg-panel rounded-lg p-3 border border-line">
                <div className="flex justify-between text-xs text-muted mb-1">
                  <span>Dimensions:</span>
                  <span className="font-medium text-foreground">
                    {size.width}×{size.height}
                  </span>
                </div>
                <div className="flex justify-between text-xs text-muted">
                  <span>Aspect Ratio:</span>
                  <span className="font-medium text-foreground">
                    {size.aspectRatio}
                  </span>
                </div>
              </div>
            </div>
          );
        })}
      </div>

      <div className="max-w-4xl mx-auto mb-8">
        <button
          type="button"
          onClick={() => setShowAdvanced(!showAdvanced)}
          className="flex items-center gap-2 text-secondary font-medium hover:text-brand-ink transition-colors mb-4"
        >
          <Settings size={18} />
          <span>Advanced Settings (Quality & Model)</span>
          {showAdvanced ? <ChevronUp size={18} /> : <ChevronDown size={18} />}
        </button>

        {showAdvanced && (
          <div className="space-y-8 animate-in fade-in slide-in-from-top-4 duration-300">
            <div className="bg-panel rounded-xl shadow-sm border border-line p-6">
              <div className="flex items-center gap-2 mb-4">
                <Sparkles className="text-brand-ink" size={20} />
                <h4 className="font-bold text-foreground">Image Quality</h4>
              </div>
              <p className="text-sm text-secondary mb-4">
                Select the resolution for your generated images
              </p>

              <div className="grid grid-cols-3 gap-3">
                {(['1K', '2K', '4K'] as const).map((res) => (
                  <button
                    key={res}
                    type="button"
                    onClick={() => onResolutionChange(res)}
                    className={`p-4 rounded-lg border-2 transition-all ${
                      resolution === res
                        ? 'border-amber-600 bg-brand-soft text-brand-ink'
                        : 'border-line hover:border-brand-line text-secondary'
                    }`}
                  >
                    <div className="font-bold text-lg">{res}</div>
                    <div className="text-xs mt-1">
                      {res === '1K' && 'Fast & Efficient'}
                      {res === '2K' && 'Balanced Quality'}
                      {res === '4K' && 'Highest Quality'}
                    </div>
                  </button>
                ))}
              </div>
            </div>

            <div className="bg-panel rounded-xl shadow-sm border border-line p-6">
              <h3 className="text-xl font-bold mb-4">
                Select AI Model (Primary Image)
              </h3>
              <p className="text-secondary mb-4">
                Choose the model used to generate the initial square image.
              </p>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div
                  onClick={() => onModelChange('nano-banana-pro')}
                  className={`p-4 rounded-lg border-2 cursor-pointer transition-all ${
                    model === 'nano-banana-pro'
                      ? 'border-amber-600 bg-brand-soft'
                      : 'border-line hover:border-brand-line'
                  }`}
                >
                  <div className="flex items-center justify-between mb-2">
                    <span className="font-bold text-lg">Nano Banana Pro</span>
                    {model === 'nano-banana-pro' && (
                      <Check className="text-brand-ink" size={20} />
                    )}
                  </div>
                  <p className="text-sm text-secondary">
                    Fast, efficient, and versatile across ad styles. (Default)
                  </p>
                </div>

                <div
                  onClick={() => onModelChange('imagen4')}
                  className={`p-4 rounded-lg border-2 cursor-pointer transition-all ${
                    model === 'imagen4'
                      ? 'border-amber-600 bg-brand-soft'
                      : 'border-line hover:border-brand-line'
                  }`}
                >
                  <div className="flex items-center justify-between mb-2">
                    <span className="font-bold text-lg">Google Imagen 3</span>
                    {model === 'imagen4' && (
                      <Check className="text-brand-ink" size={20} />
                    )}
                  </div>
                  <p className="text-sm text-secondary">
                    High fidelity photorealistic rendering.
                  </p>
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

export interface CampaignDetailsStepProps {
  brandId?: string;
  productId?: string;
  details: CampaignDetails;
  onChange: (field: keyof CampaignDetails, value: string) => void;
}

export function CampaignDetailsStep({
  brandId,
  productId,
  details,
  onChange,
}: CampaignDetailsStepProps) {
  const offerInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    offerInputRef.current?.focus();
  }, []);

  return (
    <>
      <LeadRouterBrief
        key={`${brandId ?? ''}:${productId ?? ''}`}
        brandId={brandId}
        productId={productId}
        onUseOffer={(offer: string) => onChange('offer', offer)}
      />
      <div>
        <h3 className="text-xl font-bold mb-4">Campaign Details</h3>
        <p className="text-secondary mb-6">
          Provide details to customize your ad copy
        </p>

        <div className="max-w-2xl space-y-4">
          <div>
            <label className="block text-sm font-medium text-secondary mb-2">
              Offer / Promotion *
            </label>
            <input
              ref={offerInputRef}
              type="text"
              value={details.offer}
              onChange={(event) => onChange('offer', event.target.value)}
              placeholder="50% off seasonal bundle or zero-down installation"
              className="w-full px-4 py-3 border border-line-strong rounded-lg focus:ring-2 focus:ring-amber-500 focus:border-transparent"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-secondary mb-2">
              Urgency / Timing
            </label>
            <input
              type="text"
              value={details.urgency}
              onChange={(event) => onChange('urgency', event.target.value)}
              placeholder="Limited time, ends Friday, while supplies last"
              className="w-full px-4 py-3 border border-line-strong rounded-lg focus:ring-2 focus:ring-amber-500 focus:border-transparent"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-secondary mb-2">
              Key Messaging *
            </label>
            <textarea
              value={details.messaging}
              onChange={(event) => onChange('messaging', event.target.value)}
              placeholder="Clinically tested results, 25-year warranty, free shipping"
              rows={3}
              className="w-full px-4 py-3 border border-line-strong rounded-lg focus:ring-2 focus:ring-amber-500 focus:border-transparent"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-secondary mb-2">
              Visual Angle (Optional)
            </label>
            <input
              type="text"
              value={details.angle || ''}
              onChange={(event) => onChange('angle', event.target.value)}
              placeholder="Low angle hero shot, top-down flat lay, close-up macro"
              className="w-full px-4 py-3 border border-line-strong rounded-lg focus:ring-2 focus:ring-amber-500 focus:border-transparent"
            />
            <p className="text-xs text-muted mt-1">
              Overrides the template default subject matter and angle.
            </p>
          </div>
        </div>
      </div>
    </>
  );
}

function ReviewItem({
  label,
  value,
  icon: Icon,
}: {
  label: string;
  value?: string | null;
  icon: LucideIcon;
}) {
  return (
    <div className="flex items-center gap-2 p-3 bg-subtle rounded-lg">
      <Icon className="text-brand-ink flex-shrink-0" size={18} />
      <div className="min-w-0">
        <div className="text-xs font-medium text-muted">{label}</div>
        <div className="text-sm text-foreground truncate">{value || 'Unset'}</div>
      </div>
    </div>
  );
}

export interface ReviewStepProps {
  wizardData: ImageAdWizardData;
  customCopyPrompt: string;
  onCustomCopyPromptChange: (prompt: string) => void;
}

export function ReviewStep({
  wizardData,
  customCopyPrompt,
  onCustomCopyPromptChange,
}: ReviewStepProps) {
  const [showPrompt, setShowPrompt] = useState(false);

  useEffect(() => {
    if (!customCopyPrompt) {
      onCustomCopyPromptChange(buildDefaultCopyPrompt(wizardData));
    }
  }, [customCopyPrompt, onCustomCopyPromptChange, wizardData]);

  return (
    <div>
      <h3 className="text-xl font-bold mb-4">Review Your Selections</h3>
      <p className="text-secondary mb-6">
        Verify everything looks accurate before generating
      </p>

      <div className="grid grid-cols-2 gap-3 max-w-3xl">
        <ReviewItem label="Brand" value={wizardData.brand?.name} icon={Briefcase} />
        <ReviewItem label="Product" value={wizardData.product?.name} icon={Package} />
        <ReviewItem
          label="Target Audience"
          value={wizardData.profile?.name}
          icon={Users}
        />
        <ReviewItem
          label="Template"
          value={wizardData.template?.name || wizardData.template?.template_category}
          icon={Image}
        />
        <ReviewItem
          label="Variations"
          value={`${wizardData.variationCount} ads`}
          icon={Hash}
        />
        <ReviewItem
          label="Image Sizes"
          value={`${wizardData.imageSizes.length} size${wizardData.imageSizes.length > 1 ? 's' : ''}`}
          icon={Image}
        />
        <ReviewItem
          label="Offer"
          value={wizardData.campaignDetails.offer}
          icon={FileText}
        />
        <ReviewItem
          label="Messaging"
          value={wizardData.campaignDetails.messaging}
          icon={FileText}
        />
      </div>

      <div className="mt-6 max-w-3xl bg-panel rounded-xl shadow-sm border border-line">
        <button
          type="button"
          onClick={() => setShowPrompt(!showPrompt)}
          className="w-full p-4 flex items-center justify-between hover:bg-subtle transition-colors rounded-xl"
        >
          <div className="flex items-center gap-2">
            <Sparkles className="text-brand-ink" size={18} />
            <h4 className="font-bold text-foreground text-sm">
              AI Copy Generation Prompt
            </h4>
            <span className="text-xs text-muted">(Advanced)</span>
          </div>
          <ChevronRight
            className={`text-faint transition-transform ${showPrompt ? 'rotate-90' : ''}`}
            size={18}
          />
        </button>

        {showPrompt && (
          <div className="px-4 pb-4 border-t border-line-soft">
            <p className="text-xs text-secondary mb-3 mt-3">
              Customize the AI prompt used to generate your ad copy:
            </p>
            <textarea
              value={customCopyPrompt}
              onChange={(event) => onCustomCopyPromptChange(event.target.value)}
              className="w-full h-64 p-3 text-xs font-mono border border-line-strong rounded-lg focus:ring-2 focus:ring-amber-500 focus:border-transparent resize-none"
              placeholder="Enter custom copy prompt"
            />
            <div className="flex items-center justify-between mt-2">
              <button
                type="button"
                onClick={() =>
                  onCustomCopyPromptChange(buildDefaultCopyPrompt(wizardData))
                }
                className="text-xs text-brand-ink font-medium"
              >
                Reset to Default
              </button>
              <span className="text-xs text-muted">
                {customCopyPrompt.length} characters
              </span>
            </div>
          </div>
        )}
      </div>

      <div className="mt-6 bg-brand-soft border border-brand-line rounded-lg p-4 max-w-3xl">
        <p className="text-sm text-brand-ink">
          <strong>Ready to generate!</strong> Click &quot;Generate Ad Copy&quot; to
          create {wizardData.variationCount} AI-powered ad
          {wizardData.variationCount > 1 ? 's' : ''} based on your selections.
        </p>
      </div>
    </div>
  );
}
