import React, { useEffect, useState } from 'react';
import { ArrowRight, Download, FileText, Image } from 'lucide-react';
import { Link } from 'react-router-dom';
import { safeMediaHref } from '../../utils/safeUrl';
import type { CopyVariation, GeneratedImageItem } from './types';

export interface LaunchAdModalProps {
  selectedImage: GeneratedImageItem;
  bundleImages: GeneratedImageItem[];
  copy: CopyVariation;
  onClose: () => void;
}

export function LaunchAdModal({
  selectedImage,
  bundleImages,
  copy,
  onClose,
}: LaunchAdModalProps) {
  const [viewedImage, setViewedImage] =
    useState<GeneratedImageItem>(selectedImage);
  const [imgError, setImgError] = useState(false);

  useEffect(() => {
    setViewedImage(selectedImage);
    setImgError(false);
  }, [selectedImage]);

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Ad Details"
      className="fixed inset-0 bg-black/50 backdrop-blur-sm z-50 flex items-center justify-center p-4"
      onClick={onClose}
    >
      <div
        className="bg-panel rounded-2xl shadow-2xl max-w-5xl w-full max-h-[90vh] overflow-y-auto"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="sticky top-0 bg-panel border-b border-line px-6 py-4 flex items-center justify-between rounded-t-2xl">
          <h3 className="text-xl font-bold text-foreground">Ad Details</h3>
          <button
            type="button"
            aria-label="Close modal"
            onClick={onClose}
            className="w-8 h-8 rounded-full hover:bg-inset flex items-center justify-center transition-colors"
          >
            <span className="text-2xl text-muted">×</span>
          </button>
        </div>

        <div className="p-6">
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <div className="space-y-4">
              <div className="bg-inset rounded-xl overflow-hidden aspect-square flex items-center justify-center">
                {imgError ? (
                  <div className="p-8 text-center text-danger bg-danger-soft">
                    <p className="font-bold mb-2">Failed to load image</p>
                  </div>
                ) : (
                  <img
                    src={viewedImage.url}
                    alt="Selected Ad"
                    className="w-full h-full object-contain"
                    onError={() => setImgError(true)}
                  />
                )}
              </div>

              {bundleImages.length > 1 && (
                <div>
                  <p className="text-sm font-medium text-secondary mb-2">
                    Available Sizes:
                  </p>
                  <div className="flex gap-2 overflow-x-auto pb-2">
                    {bundleImages.map((img, idx) => (
                      <button
                        key={img.id || idx}
                        type="button"
                        onClick={() => {
                          setViewedImage(img);
                          setImgError(false);
                        }}
                        className={`relative w-20 h-20 rounded-lg overflow-hidden border-2 transition-all flex-shrink-0 ${
                          viewedImage.url === img.url
                            ? 'border-amber-600 ring-2 ring-amber-200'
                            : 'border-line hover:border-brand-line'
                        }`}
                      >
                        <img
                          src={img.url}
                          alt={img.size}
                          className="w-full h-full object-cover"
                        />
                        <div className="absolute bottom-0 left-0 right-0 bg-black/60 text-white text-[10px] py-0.5 text-center truncate px-1">
                          {img.size.split(' ')[0]}
                        </div>
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>

            <div className="space-y-6">
              <div className="bg-brand-soft p-5 rounded-xl border border-brand-line">
                <h4 className="font-bold text-foreground mb-4 flex items-center gap-2">
                  <FileText size={20} className="text-brand-ink" />
                  Ad Copy
                </h4>
                <div className="space-y-3">
                  <div>
                    <span className="text-xs font-medium text-brand-ink uppercase">
                      Headline
                    </span>
                    <p className="font-bold text-foreground mt-1">
                      {copy.headline}
                    </p>
                  </div>
                  <div>
                    <span className="text-xs font-medium text-brand-ink uppercase">
                      Body Text
                    </span>
                    <p className="text-secondary text-sm whitespace-pre-line mt-1">
                      {copy.body}
                    </p>
                  </div>
                  <div>
                    <span className="text-xs font-medium text-brand-ink uppercase">
                      Call to Action
                    </span>
                    <div className="mt-1">
                      <span className="inline-block px-3 py-1 bg-amber-600 text-white rounded-full text-sm font-medium">
                        {copy.cta}
                      </span>
                    </div>
                  </div>
                </div>
              </div>

              <div className="bg-subtle p-5 rounded-xl border border-line">
                <h4 className="font-bold text-foreground mb-4 flex items-center gap-2">
                  <Image size={20} className="text-secondary" />
                  Image Details
                </h4>
                <div className="space-y-2 text-sm">
                  <div className="flex justify-between">
                    <span className="text-muted">Size:</span>
                    <span className="font-medium text-foreground">
                      {viewedImage.size}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-muted">Dimensions:</span>
                    <span className="font-medium text-foreground">
                      {viewedImage.dimensions}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-muted">Format:</span>
                    <span className="font-medium text-foreground">PNG</span>
                  </div>
                </div>
              </div>

              <div className="space-y-3">
                <a
                  href={safeMediaHref(viewedImage.url) || undefined}
                  download={`ad-${viewedImage.size}.png`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="w-full py-3 bg-brand text-white rounded-lg hover:bg-brand-hover font-bold flex items-center justify-center gap-2 transition-colors"
                >
                  <Download size={20} />
                  Download Image
                </a>
                <Link
                  to="/facebook-campaigns"
                  className="w-full py-3 bg-inset text-foreground rounded-lg hover:bg-soft font-medium flex items-center justify-center gap-2 transition-colors border border-line"
                >
                  Open Campaign Launcher
                  <ArrowRight size={18} />
                </Link>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
