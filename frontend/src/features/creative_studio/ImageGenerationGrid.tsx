import React, { useState } from 'react';
import { Check, ChevronLeft, Image } from 'lucide-react';
import { LaunchAdModal } from './LaunchAdModal';
import type { CopyVariation, GeneratedImageItem, ImageAdWizardData } from './types';

export interface ImageGenerationGridProps {
  generatedImages: GeneratedImageItem[];
  wizardData?: ImageAdWizardData;
  selectedCopy: CopyVariation | null;
  onBack: () => void;
  onRestart: () => void;
}

export function ImageGenerationGrid({
  generatedImages,
  selectedCopy,
  onBack,
  onRestart,
}: ImageGenerationGridProps) {
  const [selectedImageIndex, setSelectedImageIndex] = useState<number | null>(
    null,
  );

  if (!generatedImages || generatedImages.length === 0) {
    return (
      <div className="text-center p-8 text-danger">
        Error: No image data available.
      </div>
    );
  }

  const squareImages = generatedImages.filter((img) =>
    img.size.includes('Square'),
  );
  const displayImages =
    squareImages.length > 0 ? squareImages : generatedImages;
  const selectedImage =
    selectedImageIndex !== null ? displayImages[selectedImageIndex] : null;
  const bundleImages = selectedImage
    ? generatedImages.filter(
        (img) => img.adBundleId === selectedImage.adBundleId,
      )
    : [];
  const displayCopy = selectedCopy ?? { headline: '', body: '', cta: '' };

  return (
    <div>
      <div className="text-center mb-8">
        <div className="w-20 h-20 bg-success-soft text-success rounded-full flex items-center justify-center mx-auto mb-4">
          <Check size={40} />
        </div>
        <h2 className="text-3xl font-bold text-foreground mb-2">
          Ads Generated Successfully!
        </h2>
        <p className="text-secondary">
          Click on any image to view details and download
        </p>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-4 max-w-6xl mx-auto mb-8">
        {displayImages.map((img, index) => (
          <button
            key={img.id || index}
            type="button"
            onClick={() => setSelectedImageIndex(index)}
            className="group relative aspect-square rounded-xl overflow-hidden border-2 border-line hover:border-amber-600 transition-all hover:shadow-xl hover:scale-105"
          >
            <img
              src={img.url}
              alt={`Ad ${index + 1}`}
              className="w-full h-full object-cover"
            />
            <div className="absolute inset-0 bg-black/0 group-hover:bg-black/40 transition-all flex items-center justify-center">
              <div className="opacity-0 group-hover:opacity-100 transition-opacity text-white text-center p-4">
                <Image size={32} className="mx-auto mb-2" />
                <p className="text-sm font-medium">{img.size}</p>
                <p className="text-xs">{img.dimensions}</p>
              </div>
            </div>
            <div className="absolute bottom-2 left-2 right-2 bg-panel/90 backdrop-blur-sm rounded-lg px-2 py-1 text-xs font-medium text-foreground text-center">
              {img.size}
            </div>
          </button>
        ))}
      </div>

      <div className="flex justify-between items-center">
        <button
          type="button"
          onClick={onBack}
          className="flex items-center gap-2 px-6 py-3 bg-inset text-secondary rounded-lg hover:bg-soft font-medium transition-colors"
        >
          <ChevronLeft size={20} />
          Back to Copy
        </button>
        <button
          type="button"
          onClick={onRestart}
          className="px-6 py-3 bg-brand text-white rounded-lg hover:bg-brand-hover font-medium shadow-lg transition-colors"
        >
          Create New Ad
        </button>
      </div>

      {selectedImage && (
        <LaunchAdModal
          selectedImage={selectedImage}
          bundleImages={bundleImages}
          copy={displayCopy}
          onClose={() => setSelectedImageIndex(null)}
        />
      )}
    </div>
  );
}
