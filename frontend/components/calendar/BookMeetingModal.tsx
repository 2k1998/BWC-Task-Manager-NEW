'use client';

import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { toast } from 'sonner';
import { Button, Input, Modal, Select } from '@/components/ui';
import apiClient from '@/lib/apiClient';
import { getErrorMessage } from '@/lib/errorHandler';
import type { UserBrief } from '@/lib/api/users';

interface BookMeetingModalProps {
  /** Mount only while open — state resets by remounting. */
  onClose: () => void;
  onBooked: () => void;
  users: UserBrief[];
  currentUserId: string | null;
  /** Prefill from a clicked slot. */
  initialTargetUserId?: string | null;
  initialStart?: Date | null;
}

function toLocalInputValue(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export default function BookMeetingModal({
  onClose,
  onBooked,
  users,
  currentUserId,
  initialTargetUserId,
  initialStart,
}: BookMeetingModalProps) {
  const t = useTranslations('Calendar');
  const [targetUserId, setTargetUserId] = useState(initialTargetUserId || '');
  const [title, setTitle] = useState('');
  const [location, setLocation] = useState('');
  const [description, setDescription] = useState('');
  const [startValue, setStartValue] = useState(() => {
    const base =
      initialStart ||
      (() => {
        const d = new Date();
        d.setMinutes(0, 0, 0);
        d.setHours(d.getHours() + 1);
        return d;
      })();
    return toLocalInputValue(base);
  });
  const [durationMinutes, setDurationMinutes] = useState(60);
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!targetUserId) {
      toast.error(t('targetRequired'));
      return;
    }
    if (!title.trim()) {
      toast.error(t('titleRequired'));
      return;
    }
    if (!startValue) {
      toast.error(t('startRequired'));
      return;
    }
    const start = new Date(startValue);
    const end = new Date(start.getTime() + durationMinutes * 60 * 1000);
    try {
      setSubmitting(true);
      await apiClient.post('/calendar/meetings', {
        target_user_id: targetUserId,
        title: title.trim(),
        description: description.trim() || null,
        location: location.trim() || null,
        start_at: start.toISOString(),
        end_at: end.toISOString(),
      });
      toast.success(
        targetUserId === currentUserId ? t('toastBookedSelf') : t('toastBooked')
      );
      onBooked();
      onClose();
    } catch (err: unknown) {
      const axiosErr = err as { response?: { status?: number } };
      if (axiosErr?.response?.status === 409) {
        toast.error(getErrorMessage(err, t('slotConflict')));
      } else {
        toast.error(getErrorMessage(err, t('failedBook')));
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal isOpen onClose={onClose} title={t('bookMeeting')}>
      <form onSubmit={handleSubmit} className="space-y-4">
        <Select
          label={t('meetingWith')}
          value={targetUserId}
          onChange={(e) => setTargetUserId(e.target.value)}
          options={[
            { value: '', label: t('selectColleague') },
            ...users.map((u) => ({
              value: u.id,
              label: `${u.full_name || u.email}${u.user_type ? ` (${u.user_type})` : ''}${
                u.id === currentUserId ? ` — ${t('me')}` : ''
              }`,
            })),
          ]}
        />

        <Input
          label={`${t('meetingTitle')} *`}
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          required
        />

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label className="block text-[13px] font-medium text-gray-600 mb-1">{t('startsAt')} *</label>
            <input
              type="datetime-local"
              value={startValue}
              onChange={(e) => setStartValue(e.target.value)}
              required
              className="w-full border border-gray-200 rounded-md px-3 py-2 text-[15px] text-gray-800 focus:outline-none focus:ring-1 focus:ring-[#D1AE62] focus:border-[#D1AE62]"
            />
          </div>
          <Select
            label={t('duration')}
            value={String(durationMinutes)}
            onChange={(e) => setDurationMinutes(Number(e.target.value))}
            options={[
              { value: '30', label: t('durationMinutes', { minutes: 30 }) },
              { value: '60', label: t('durationHour') },
              { value: '90', label: t('durationMinutes', { minutes: 90 }) },
              { value: '120', label: t('durationHours', { hours: 2 }) },
            ]}
          />
        </div>

        <Input label={t('location')} value={location} onChange={(e) => setLocation(e.target.value)} />

        <div>
          <label className="block text-[13px] font-medium text-gray-600 mb-1">{t('description')}</label>
          <textarea
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            rows={3}
            className="w-full border border-gray-200 rounded-md px-3 py-2 text-[15px] text-gray-800 focus:outline-none focus:ring-1 focus:ring-[#D1AE62] focus:border-[#D1AE62]"
          />
        </div>

        <p className="text-xs text-gray-500">{t('bookingHint')}</p>

        <div className="flex justify-end gap-3 pt-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            {t('cancel')}
          </Button>
          <Button type="submit" disabled={submitting}>
            {submitting ? t('booking') : t('book')}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
