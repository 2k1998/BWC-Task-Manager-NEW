'use client';

import { useEffect, useMemo, useState } from 'react';
import { useTranslations } from 'next-intl';
import { toast } from 'sonner';
import ProtectedLayout from '@/components/ProtectedLayout';
import MemberAvatar from '@/components/chat/MemberAvatar';
import { useLanguage } from '@/context/LanguageContext';
import { Button, Card, ErrorState, Input, LoadingSkeleton } from '@/components/ui';
import apiClient from '@/lib/apiClient';
import { getErrorMessage } from '@/lib/errorHandler';
import type { ProfileMeResponse } from '@/lib/types';

const MAX_PROFILE_PHOTO_BYTES = 5 * 1024 * 1024;
const ALLOWED_PROFILE_PHOTO_TYPES = new Set(['image/jpeg', 'image/png', 'image/webp', 'image/gif']);

interface ProfileFormState {
  bio: string;
  birthday: string;
  photoFile: File | null;
}

export default function ProfilePage() {
  const tProfile = useTranslations('Profile');
  const tCommon = useTranslations('Common');
  const tAuth = useTranslations('Auth');
  const { language, setLanguage } = useLanguage();
  const [profile, setProfile] = useState<ProfileMeResponse | null>(null);
  const [form, setForm] = useState<ProfileFormState>({ bio: '', birthday: '', photoFile: null });
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [photoError, setPhotoError] = useState<string | null>(null);

  const previewUrl = useMemo(() => {
    if (form.photoFile) return URL.createObjectURL(form.photoFile);
    return profile?.profile_photo_url || null;
  }, [form.photoFile, profile?.profile_photo_url]);

  useEffect(() => {
    return () => {
      if (previewUrl && form.photoFile) URL.revokeObjectURL(previewUrl);
    };
  }, [previewUrl, form.photoFile]);

  const fetchProfile = async () => {
    try {
      setLoading(true);
      setError(null);
      const response = await apiClient.get<ProfileMeResponse>('/profile/me');
      const data = response.data || {};
      setProfile(data);
      setForm({
        bio: data.bio || '',
        birthday: data.birthday ? data.birthday.slice(0, 10) : '',
        photoFile: null,
      });
    } catch (err) {
      setError(getErrorMessage(err, 'Failed to load profile.'));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchProfile();
  }, []);

  const handlePhotoChange = (file: File | null) => {
    setPhotoError(null);
    if (!file) {
      setForm((prev) => ({ ...prev, photoFile: null }));
      return;
    }
    if (!ALLOWED_PROFILE_PHOTO_TYPES.has(file.type)) {
      setPhotoError(tProfile('photoInvalidType'));
      toast.error(tProfile('photoInvalidType'));
      return;
    }
    if (file.size > MAX_PROFILE_PHOTO_BYTES) {
      setPhotoError(tProfile('photoTooLarge'));
      toast.error(tProfile('photoTooLarge'));
      return;
    }
    setForm((prev) => ({ ...prev, photoFile: file }));
  };

  const handleSave = async () => {
    try {
      setSaving(true);
      setPhotoError(null);
      let nextProfile = profile;

      if (form.photoFile) {
        const fd = new FormData();
        fd.append('file', form.photoFile);
        try {
          const uploadResponse = await apiClient.post<ProfileMeResponse>('/profile/me/photo', fd, {
            headers: { 'Content-Type': 'multipart/form-data' },
          });
          nextProfile = uploadResponse.data;
          setProfile(nextProfile);
        } catch (err) {
          const message = getErrorMessage(err, tProfile('photoUploadFailed'));
          setPhotoError(message);
          toast.error(message);
          return;
        }
      }

      const saveResponse = await apiClient.put<ProfileMeResponse>('/profile/me', {
        bio: form.bio.trim() || null,
        birthday: form.birthday || null,
      });
      nextProfile = {
        ...saveResponse.data,
        profile_photo_url: saveResponse.data.profile_photo_url || nextProfile?.profile_photo_url || null,
      };
      setProfile(nextProfile);
      setForm({
        bio: nextProfile.bio || '',
        birthday: nextProfile.birthday ? nextProfile.birthday.slice(0, 10) : '',
        photoFile: null,
      });
      toast.success(tCommon('success'));
    } catch (err) {
      toast.error(getErrorMessage(err, tProfile('saveFailed')));
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <ProtectedLayout>
        <LoadingSkeleton variant="card" count={2} />
      </ProtectedLayout>
    );
  }

  if (error) {
    return (
      <ProtectedLayout>
        <ErrorState message={error} onRetry={fetchProfile} />
      </ProtectedLayout>
    );
  }

  const displayName = `${profile?.first_name || ''} ${profile?.last_name || ''}`.trim() || profile?.username || 'Profile';

  return (
    <ProtectedLayout>
      <div className="max-w-4xl mx-auto space-y-6">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">{tProfile('editProfile')}</h1>
          <p className="text-gray-600 text-sm">Manage your account details and profile information.</p>
        </div>

        <Card className="space-y-5">
          <div className="flex flex-col sm:flex-row items-center sm:items-start gap-4">
            <div className="w-16 h-16 rounded-full border border-gray-200 overflow-hidden bg-gray-100 flex items-center justify-center">
              <MemberAvatar name={displayName} photoUrl={previewUrl} size={64} />
            </div>
            <div className="text-center sm:text-left">
              <label className="block text-[13px] font-medium text-gray-600 mb-1">{tProfile('changePhoto')}</label>
              <input
                type="file"
                accept="image/jpeg,image/png,image/webp,image/gif"
                onChange={(e) => handlePhotoChange(e.target.files?.[0] || null)}
                className="text-sm text-gray-700"
              />
              <p className="text-xs text-gray-500 mt-1">{tProfile('photoHint')}</p>
              {photoError ? <p className="text-xs text-red-600 mt-1">{photoError}</p> : null}
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <Input label="Name" value={`${profile?.first_name || ''} ${profile?.last_name || ''}`.trim()} disabled />
            <Input label="Username" value={profile?.username || ''} disabled />
            <Input label={tAuth('email')} value={profile?.email || ''} disabled />
            <Input label="User Type" value={profile?.user_type || ''} disabled />
          </div>

          <Input
            label="Birthday"
            type="date"
            value={form.birthday}
            onChange={(e) => setForm((prev) => ({ ...prev, birthday: e.target.value }))}
          />

          <div className="flex justify-center">
            <div className="inline-flex rounded-md shadow-sm" role="group" aria-label="Language toggle">
              <button
                type="button"
                onClick={() => setLanguage('en')}
                className={`px-4 py-2 text-sm font-medium border rounded-l-lg ${
                  language === 'en'
                    ? 'bg-primary-gold/10 text-brand-brown border-primary-gold/40'
                    : 'bg-white text-gray-700 border-gray-200 hover:bg-gray-50'
                }`}
              >
                English
              </button>
              <button
                type="button"
                onClick={() => setLanguage('el')}
                className={`px-4 py-2 text-sm font-medium border rounded-r-lg ${
                  language === 'el'
                    ? 'bg-primary-gold/10 text-brand-brown border-primary-gold/40'
                    : 'bg-white text-gray-700 border-gray-200 hover:bg-gray-50'
                }`}
              >
                Greek
              </button>
            </div>
          </div>

          <div>
            <label className="block text-[13px] font-medium text-gray-600 mb-1">Bio</label>
            <textarea
              value={form.bio}
              onChange={(e) => setForm((prev) => ({ ...prev, bio: e.target.value }))}
              rows={4}
              className="w-full border border-gray-200 rounded-md px-3 py-2 text-[15px] text-gray-800 focus:outline-none focus:ring-1 focus:ring-[#D1AE62] focus:border-[#D1AE62]"
              placeholder="Tell your team a bit about yourself..."
            />
          </div>

          <div className="flex justify-end">
            <Button type="button" onClick={handleSave} disabled={saving} className="w-full sm:w-auto">
              {saving ? `${tCommon('loading')}...` : tCommon('save')}
            </Button>
          </div>
        </Card>
      </div>
    </ProtectedLayout>
  );
}
