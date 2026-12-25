import React, { useEffect, useState } from 'react';
import {
  Briefcase,
  Check,
  ChevronLeft,
  ChevronRight,
  FileText,
  Hash,
  Image,
  Package,
  Sparkles,
  Users,
  type LucideIcon,
} from 'lucide-react';
import { Link } from 'react-router-dom';
import BrandSelectionStep from '../../components/steps/BrandSelectionStep';
import ProductSelectionStep from '../../components/steps/ProductSelectionStep';
import ProfileSelectionStep from '../../components/steps/ProfileSelectionStep';
import { useAuth } from '../../context/AuthContext';
import { useBrands } from '../../context/BrandContext';
import { useInstallation } from '../../context/InstallationContext';
import { useToast } from '../../context/ToastContext';
import { CopyVariationsPanel } from './CopyVariationsPanel';
import {
  CampaignDetailsStep,
  ImageSizeStep,
  ReviewStep,
  TemplateOrStyleStep,
  VariationCountStep,
} from './ImageAdSetupPanel';
import { ImageGenerationGrid } from './ImageGenerationGrid';
import {
  DEFAULT_CAMPAIGN_DETAILS,
  IMAGE_SIZE_OPTIONS,
  generateAdCopy,
  generateAdImages,
} from './creativeStudioApi';
import type {
  BrandOption,
  CampaignDetails,
  CopyVariation,
  CustomerProfileOption,
  GeneratedCopyPayload,
  GeneratedImageItem,
  ImageAdWizardData,
  ProductOption,
} from './types';

interface WizardStepMeta {
  id: number;
  name: string;
  icon: LucideIcon;
}

const WIZARD_STEPS: WizardStepMeta[] = [
  { id: 1, name: 'Brand', icon: Briefcase },
  { id: 2, name: 'Product', icon: Package },
  { id: 3, name: 'Profile', icon: Users },
  { id: 4, name: 'Template', icon: Image },
  { id: 5, name: 'Variations', icon: Hash },
  { id: 6, name: 'Size', icon: Image },
  { id: 7, name: 'Campaign', icon: FileText },
  { id: 8, name: 'Review', icon: Check },
];

function createInitialWizardData(userId?: string): ImageAdWizardData {
  let savedDetails: CampaignDetails = DEFAULT_CAMPAIGN_DETAILS;
  try {
    const raw = localStorage.getItem(`imageAds_campaignDetails:${userId}`);
    if (raw) {
      savedDetails = { ...DEFAULT_CAMPAIGN_DETAILS, ...JSON.parse(raw) };
    }
  } catch {
    savedDetails = DEFAULT_CAMPAIGN_DETAILS;
  }

  return {
    brand: null,
    product: null,
    profile: null,
    template: null,
    variationCount: 3,
    imageSizes: [IMAGE_SIZE_OPTIONS[0]],
    resolution: '1K',
    campaignDetails: savedDetails,
    model: 'nano-banana-pro',
    useProductShots: false,
  };
}

export function ImageAdsPage() {
  const { brands, customerProfiles } = useBrands();
  const { state: installation } = useInstallation() as {
    state: { capabilities?: { image_ad_workflow?: boolean } } | null;
  };
  const { showError } = useToast();
  const { authFetch, user } = useAuth() as {
    authFetch: (url: string, init?: RequestInit) => Promise<Response>;
    user: { id?: string } | null;
  };

  const [currentStep, setCurrentStep] = useState(1);
  const [generating, setGenerating] = useState(false);
  const [generatedCopy, setGeneratedCopy] =
    useState<GeneratedCopyPayload | null>(null);
  const [generatedImages, setGeneratedImages] = useState<GeneratedImageItem[]>(
    [],
  );
  const [selectedCopy, setSelectedCopy] = useState<CopyVariation | null>(null);
  const [customCopyPrompt, setCustomCopyPrompt] = useState('');
  const [customImagePrompt, setCustomImagePrompt] = useState('');
  const [templateMode, setTemplateMode] = useState<'style' | 'template'>(
    'style',
  );
  const [wizardData, setWizardData] = useState<ImageAdWizardData>(() =>
    createInitialWizardData(user?.id),
  );

  useEffect(() => {
    if (wizardData.campaignDetails) {
      localStorage.setItem(
        `imageAds_campaignDetails:${user?.id}`,
        JSON.stringify(wizardData.campaignDetails),
      );
    }
  }, [wizardData.campaignDetails, user?.id]);

  const updateData = <K extends keyof ImageAdWizardData>(
    field: K,
    value: ImageAdWizardData[K],
  ) => {
    setWizardData((prev) => ({ ...prev, [field]: value }));
  };

  const updateCampaignDetails = (
    field: keyof CampaignDetails,
    value: string,
  ) => {
    setWizardData((prev) => ({
      ...prev,
      campaignDetails: { ...prev.campaignDetails, [field]: value },
    }));
  };

  const isStepComplete = (stepId: number): boolean => {
    switch (stepId) {
      case 1:
        return wizardData.brand !== null;
      case 2:
        return wizardData.product !== null;
      case 3:
        return wizardData.profile !== null;
      case 4:
        return wizardData.template !== null;
      case 5:
        return wizardData.variationCount >= 1 && wizardData.variationCount <= 10;
      case 6:
        return wizardData.imageSizes.length > 0;
      case 7:
        return Boolean(
          wizardData.campaignDetails.offer &&
            wizardData.campaignDetails.messaging,
        );
      default:
        return true;
    }
  };

  const canNavigateTo = (stepId: number): boolean => {
    if (stepId < currentStep) return true;
    for (let i = 1; i < stepId; i += 1) {
      if (!isStepComplete(i)) return false;
    }
    return true;
  };

  const nextStep = () => {
    if (currentStep < WIZARD_STEPS.length) {
      setCurrentStep((prev) => prev + 1);
    }
  };

  const prevStep = () => {
    if (currentStep > 1) {
      setCurrentStep((prev) => prev - 1);
    }
  };

  const handleGenerateCopy = async () => {
    if (!installation?.capabilities?.image_ad_workflow) {
      showError(
        'Connect Gemini and fal.ai in Settings → Integrations before generating.',
      );
      return;
    }
    setGenerating(true);
    try {
      const data = await generateAdCopy(
        wizardData,
        authFetch,
        customCopyPrompt || undefined,
      );
      setGeneratedCopy(data);
      setCurrentStep(9);
    } catch (error) {
      showError(
        error instanceof Error
          ? error.message
          : 'Copy generation failed. Check your connections in Settings.',
      );
    } finally {
      setGenerating(false);
    }
  };

  const handleImageGeneration = async (copy: CopyVariation) => {
    setSelectedCopy(copy);
    setGenerating(true);
    try {
      const data = await generateAdImages(
        { wizardData, copy, customPrompt: customImagePrompt },
        authFetch,
      );
      setGeneratedImages(data.images || []);
      setCurrentStep(10);
    } catch (error) {
      showError(
        error instanceof Error
          ? error.message
          : 'Image generation failed. Check your connections in Settings.',
      );
    } finally {
      setGenerating(false);
    }
  };

  const handleRestart = () => {
    setGeneratedCopy(null);
    setGeneratedImages([]);
    setSelectedCopy(null);
    setCustomCopyPrompt('');
    setCustomImagePrompt('');
    setWizardData(createInitialWizardData(user?.id));
    setCurrentStep(1);
  };

  const brandProfiles = (customerProfiles as CustomerProfileOption[]).filter(
    (profile: CustomerProfileOption) =>
      wizardData.brand?.profileIds?.includes(profile.id),
  );

  return (
    <div className="max-w-5xl mx-auto">
      {!installation?.capabilities?.image_ad_workflow && (
        <div className="studio-panel p-4 mb-5 text-sm" role="status">
          Connect Gemini for copy and fal.ai for images before generating.{' '}
          <Link
            to="/settings?tab=integrations"
            className="text-brand-ink underline"
          >
            Open integration settings
          </Link>
        </div>
      )}

      <div className="mb-8">
        <h1 className="text-3xl font-bold text-foreground flex items-center gap-3">
          <Image size={32} className="text-brand-ink" />
          Create Image Ads
        </h1>
        <p className="text-secondary mt-1">
          Generate AI-powered ads using winning templates
        </p>
      </div>

      <div className="mb-8 bg-panel rounded-xl shadow-sm border border-line p-6">
        <div className="grid grid-cols-4 gap-y-4 sm:flex items-center justify-between relative">
          <div className="hidden sm:block absolute left-0 top-1/2 transform -translate-y-1/2 w-full h-px bg-line -z-10" />
          {WIZARD_STEPS.map((step) => {
            const Icon = step.icon;
            const isActive = step.id === currentStep;
            const isCompleted = step.id < currentStep;
            const isClickable = canNavigateTo(step.id);

            return (
              <div
                key={step.id}
                className={`flex flex-col items-center bg-panel px-2 ${
                  isClickable
                    ? 'cursor-pointer group'
                    : 'cursor-not-allowed opacity-60'
                }`}
                onClick={() => isClickable && setCurrentStep(step.id)}
              >
                <div
                  className={`w-10 h-10 rounded-lg flex items-center justify-center mb-2 transition-all ${
                    isActive
                      ? 'bg-brand text-white'
                      : isCompleted
                        ? 'bg-green-500 text-white group-hover:bg-green-600'
                        : 'bg-soft text-muted group-hover:bg-line-strong'
                  }`}
                >
                  {isCompleted ? <Check size={20} /> : <Icon size={20} />}
                </div>
                <span
                  className={`text-xs font-medium transition-colors ${
                    isActive
                      ? 'text-brand-ink'
                      : isClickable
                        ? 'text-muted group-hover:text-secondary'
                        : 'text-faint'
                  }`}
                >
                  {step.name}
                </span>
              </div>
            );
          })}
        </div>
      </div>

      <div className="bg-panel rounded-xl shadow-sm border border-line p-8 min-h-[500px] relative">
        {generating && (
          <div className="absolute inset-0 bg-panel/80 backdrop-blur-sm z-50 flex flex-col items-center justify-center rounded-xl">
            <div className="w-16 h-16 border-4 border-brand-line border-t-amber-600 rounded-full animate-spin mb-4" />
            <h3 className="text-xl font-bold text-foreground">
              {currentStep === 9
                ? 'Generating High-Converting Images'
                : 'Generating Ad Copy'}
            </h3>
            <p className="text-muted mt-2">
              Using AI to create your campaign creatives
            </p>
          </div>
        )}

        {currentStep === 1 && (
          <BrandSelectionStep
            brands={brands}
            selectedBrand={wizardData.brand}
            onSelect={(brand: BrandOption) => {
              updateData('brand', brand);
              nextStep();
            }}
          />
        )}

        {currentStep === 2 && (
          <ProductSelectionStep
            products={wizardData.brand?.products || []}
            selectedProduct={wizardData.product}
            useProductShots={wizardData.useProductShots}
            onSelect={(product: ProductOption) => {
              updateData('product', product);
              updateData('useProductShots', false);
              nextStep();
            }}
            onToggleProductShots={(use: boolean) =>
              updateData('useProductShots', use)
            }
          />
        )}

        {currentStep === 3 && (
          <ProfileSelectionStep
            profiles={brandProfiles}
            selectedProfile={wizardData.profile}
            onSelect={(profile: CustomerProfileOption) => {
              updateData('profile', profile);
              nextStep();
            }}
          />
        )}

        {currentStep === 4 && (
          <TemplateOrStyleStep
            templateMode={templateMode}
            onModeChange={setTemplateMode}
            onSelectTemplate={(template) => {
              updateData('template', template);
              nextStep();
            }}
          />
        )}

        {currentStep === 5 && (
          <VariationCountStep
            count={wizardData.variationCount}
            onChange={(count) => updateData('variationCount', count)}
          />
        )}

        {currentStep === 6 && (
          <ImageSizeStep
            selectedSizes={wizardData.imageSizes}
            onSelect={(sizes) => updateData('imageSizes', sizes)}
            resolution={wizardData.resolution}
            onResolutionChange={(res) => updateData('resolution', res)}
            model={wizardData.model}
            onModelChange={(model) => updateData('model', model)}
          />
        )}

        {currentStep === 7 && (
          <CampaignDetailsStep
            brandId={wizardData.brand?.id}
            productId={wizardData.product?.id}
            details={wizardData.campaignDetails}
            onChange={updateCampaignDetails}
          />
        )}

        {currentStep === 8 && (
          <ReviewStep
            wizardData={wizardData}
            customCopyPrompt={customCopyPrompt}
            onCustomCopyPromptChange={setCustomCopyPrompt}
          />
        )}

        {currentStep === 9 && generatedCopy && (
          <CopyVariationsPanel
            generatedCopy={generatedCopy}
            wizardData={wizardData}
            onBack={() => setCurrentStep(8)}
            onRegenerate={handleGenerateCopy}
            isRegenerating={generating}
            onProceed={handleImageGeneration}
            customImagePrompt={customImagePrompt}
            setCustomImagePrompt={setCustomImagePrompt}
            authFetch={authFetch}
          />
        )}

        {currentStep === 10 &&
          (generatedImages.length > 0 ? (
            <ImageGenerationGrid
              generatedImages={generatedImages}
              wizardData={wizardData}
              selectedCopy={selectedCopy}
              onBack={() => setCurrentStep(9)}
              onRestart={handleRestart}
            />
          ) : (
            <div className="text-center py-12">
              <div className="w-16 h-16 bg-danger-soft text-danger rounded-full flex items-center justify-center mx-auto mb-4">
                <FileText size={32} />
              </div>
              <h3 className="text-xl font-bold text-foreground mb-2">
                Generation Error
              </h3>
              <p className="text-secondary mb-6">
                No generated images were returned by the provider.
              </p>
              <button
                type="button"
                onClick={() => setCurrentStep(9)}
                className="px-6 py-3 bg-soft text-secondary rounded-lg hover:bg-line-strong font-medium transition-colors"
              >
                Go Back
              </button>
            </div>
          ))}
      </div>

      {currentStep <= 8 && (
        <div className="mt-6 flex items-center justify-between">
          <button
            type="button"
            onClick={prevStep}
            disabled={currentStep === 1}
            className={`flex items-center gap-2 px-6 py-3 rounded-lg font-medium transition-colors ${
              currentStep === 1
                ? 'bg-inset text-faint cursor-not-allowed'
                : 'bg-inset text-secondary hover:bg-soft'
            }`}
          >
            <ChevronLeft size={20} />
            Back
          </button>

          {currentStep === 8 ? (
            <button
              type="button"
              onClick={() => void handleGenerateCopy()}
              disabled={!isStepComplete(currentStep) || generating}
              className="flex items-center gap-2 px-8 py-3 bg-brand text-white rounded-lg hover:bg-brand-hover font-medium shadow-lg disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              <Sparkles
                size={20}
                className={generating ? 'animate-spin' : ''}
              />
              {generating ? 'Generating Copy' : 'Generate Ad Copy'}
            </button>
          ) : (
            <button
              type="button"
              onClick={nextStep}
              disabled={!isStepComplete(currentStep)}
              className="flex items-center gap-2 px-6 py-3 bg-brand text-white rounded-lg hover:bg-brand-hover font-medium shadow-lg disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              Continue
              <ChevronRight size={20} />
            </button>
          )}
        </div>
      )}
    </div>
  );
}
