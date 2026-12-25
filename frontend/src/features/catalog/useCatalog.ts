import { useCallback, useEffect, useState } from 'react';
import {
  createBrand,
  createProduct,
  createProfile,
  deleteBrand,
  deleteProduct,
  deleteProfile,
  listBrands,
  listProfiles,
  updateBrand,
  updateProduct,
  updateProfile,
} from './catalogApi';
import type {
  CatalogBrand,
  CatalogBrandInput,
  CatalogProduct,
  CatalogProductCreateInput,
  CatalogProductUpdateInput,
  CustomerProfile,
  CustomerProfileInput,
} from './types';

export interface UseCatalogOptions {
  enabled?: boolean;
}

export interface UseCatalogResult {
  brands: CatalogBrand[];
  profiles: CustomerProfile[];
  activeBrandId: string | null;
  setActiveBrandId: (brandId: string | null) => void;
  loading: boolean;
  error: string | null;
  reload: () => Promise<void>;
  addBrand: (input: CatalogBrandInput) => Promise<CatalogBrand>;
  saveBrand: (brandId: string, input: CatalogBrandInput) => Promise<CatalogBrand>;
  removeBrand: (brandId: string) => Promise<void>;
  addProduct: (input: CatalogProductCreateInput) => Promise<CatalogProduct>;
  saveProduct: (productId: string, input: CatalogProductUpdateInput) => Promise<CatalogProduct>;
  removeProduct: (productId: string) => Promise<void>;
  addProfile: (input: CustomerProfileInput) => Promise<CustomerProfile>;
  saveProfile: (profileId: string, input: CustomerProfileInput) => Promise<void>;
  removeProfile: (profileId: string) => Promise<void>;
}

export function useCatalog(options?: UseCatalogOptions): UseCatalogResult {
  const enabled = options?.enabled ?? true;
  const [brands, setBrands] = useState<CatalogBrand[]>([]);
  const [profiles, setProfiles] = useState<CustomerProfile[]>([]);
  const [activeBrandId, setActiveBrandId] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(enabled);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    if (!enabled) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const [brandsData, profilesData] = await Promise.all([listBrands(), listProfiles()]);
      setBrands(Array.isArray(brandsData) ? brandsData : []);
      setProfiles(Array.isArray(profilesData) ? profilesData : []);
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to load catalog';
      setError(msg);
      setBrands([]);
      setProfiles([]);
    } finally {
      setLoading(false);
    }
  }, [enabled]);

  useEffect(() => {
    void reload();
  }, [reload]);

  const addBrand = useCallback(
    async (input: CatalogBrandInput) => {
      const created = await createBrand(input);
      await reload();
      return created;
    },
    [reload],
  );

  const saveBrand = useCallback(
    async (brandId: string, input: CatalogBrandInput) => {
      const updated = await updateBrand(brandId, input);
      await reload();
      return updated;
    },
    [reload],
  );

  const removeBrand = useCallback(
    async (brandId: string) => {
      await deleteBrand(brandId);
      if (activeBrandId === brandId) {
        setActiveBrandId(null);
      }
      await reload();
    },
    [activeBrandId, reload],
  );

  const addProduct = useCallback(
    async (input: CatalogProductCreateInput) => {
      const created = await createProduct(input);
      await reload();
      return created;
    },
    [reload],
  );

  const saveProduct = useCallback(
    async (productId: string, input: CatalogProductUpdateInput) => {
      const updated = await updateProduct(productId, input);
      await reload();
      return updated;
    },
    [reload],
  );

  const removeProduct = useCallback(
    async (productId: string) => {
      await deleteProduct(productId);
      await reload();
    },
    [reload],
  );

  const addProfile = useCallback(
    async (input: CustomerProfileInput) => {
      const created = await createProfile(input);
      await reload();
      return created;
    },
    [reload],
  );

  const saveProfile = useCallback(
    async (profileId: string, input: CustomerProfileInput) => {
      await updateProfile(profileId, input);
      await reload();
    },
    [reload],
  );

  const removeProfile = useCallback(
    async (profileId: string) => {
      await deleteProfile(profileId);
      await reload();
    },
    [reload],
  );

  return {
    brands,
    profiles,
    activeBrandId,
    setActiveBrandId,
    loading,
    error,
    reload,
    addBrand,
    saveBrand,
    removeBrand,
    addProduct,
    saveProduct,
    removeProduct,
    addProfile,
    saveProfile,
    removeProfile,
  };
}
