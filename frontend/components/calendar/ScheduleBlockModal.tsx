'use client';

import { useState } from 'react';
import { format } from 'date-fns';
import { useTranslations } from 'next-intl';
import { toast } from 'sonner';
import { Badge, Button, Modal } from '@/components/ui';
import apiClient from '@/lib/apiClient';
import { getErrorMessage } from '@/lib/errorHandler';
import type { ScheduleBlock } from '@/lib/types';

interface ScheduleBlockModalProps {
  block: ScheduleBlock | null;
  currentUserId: string | null;
  onClose: () => void;
  onChanged: () => void;
}

const DISCUSS_OPTIONS = [15, 30, 60];

export default function ScheduleBlockModal({
  block,
  currentUserId,
  onClose,
  onChanged,
}: ScheduleBlockModalProps) {
  const t = useTranslations('Calendar');
  const [showDiscussOptions, setShowDiscussOptions] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  if (!block) return null;

  const isMeeting = block.source === 'meeting';
  const canRespond = Boolean(block.can_respond);
  const canCancel =
    isMeeting &&
    Boolean(currentUserId) &&
    (block.organizer_user_id === currentUserId || block.target_user_id === currentUserId);

  const respond = async (status: 'approved' | 'discuss' | 'declined', minutes?: number) => {
    try {
      setSubmitting(true);
      await apiClient.post(`/calendar/meetings/${block.id}/respond`, {
        status,
        discuss_in_minutes: status === 'discuss' ? minutes ?? 30 : undefined,
      });
      if (status === 'approved') toast.success(t('toastMeetingApproved'));
      else if (status === 'declined') toast.success(t('toastMeetingDeclined'));
      else toast.success(t('toastMeetingDiscuss', { minutes: minutes ?? 30 }));
      onChanged();
      onClose();
    } catch (err) {
      toast.error(getErrorMessage(err, t('failedRespond')));
    } finally {
      setSubmitting(false);
      setShowDiscussOptions(false);
    }
  };

  const cancelMeeting = async () => {
    try {
      setSubmitting(true);
      await apiClient.delete(`/calendar/meetings/${block.id}`);
      toast.success(t('toastMeetingCancelled'));
      onChanged();
      onClose();
    } catch (err) {
      toast.error(getErrorMessage(err, t('failedCancelMeeting')));
    } finally {
      setSubmitting(false);
    }
  };

  const sourceLabel =
    block.source === 'external'
      ? t('sourceExternal')
      : block.source === 'task'
      ? t('sourceTask')
      : block.source === 'event'
      ? t('sourceEvent')
      : t('sourceMeeting');

  const statusColor =
    block.status === 'approved'
      ? 'green'
      : block.status === 'declined'
      ? 'red'
      : block.status === 'discuss'
      ? 'blue'
      : 'yellow';

  return (
    <Modal isOpen={Boolean(block)} onClose={onClose} title={block.title}>
      <div className="space-y-4">
        <div className="flex items-center gap-2 flex-wrap">
          <Badge color="gray">{sourceLabel}</Badge>
          {isMeeting && block.status ? (
            <Badge color={statusColor}>
              {t(`meetingStatuses.${block.status}` as Parameters<typeof t>[0])}
            </Badge>
          ) : null}
        </div>

        <div>
          <p className="text-sm text-gray-500 mb-1">{t('when')}</p>
          <p className="text-[15px] text-gray-800">
            {block.is_all_day
              ? format(new Date(block.start_at), 'PPP')
              : `${format(new Date(block.start_at), 'PPp')} – ${format(new Date(block.end_at), 'p')}`}
          </p>
        </div>

        {block.organizer_name ? (
          <div>
            <p className="text-sm text-gray-500 mb-1">{t('organizer')}</p>
            <p className="text-[15px] text-gray-800">{block.organizer_name}</p>
          </div>
        ) : null}

        {block.location ? (
          <div>
            <p className="text-sm text-gray-500 mb-1">{t('location')}</p>
            <p className="text-[15px] text-gray-800">{block.location}</p>
          </div>
        ) : null}

        {block.description ? (
          <div>
            <p className="text-sm text-gray-500 mb-1">{t('description')}</p>
            <p className="text-[15px] text-gray-800 whitespace-pre-wrap">{block.description}</p>
          </div>
        ) : null}

        {block.is_masked ? <p className="text-xs text-gray-500">{t('maskedHint')}</p> : null}

        {canRespond && showDiscussOptions ? (
          <div className="border border-gray-200 rounded-md p-3 space-y-2">
            <p className="text-sm text-gray-700">{t('discussPrompt')}</p>
            <div className="flex flex-wrap gap-2">
              {DISCUSS_OPTIONS.map((minutes) => (
                <Button
                  key={minutes}
                  type="button"
                  variant="secondary"
                  disabled={submitting}
                  onClick={() => respond('discuss', minutes)}
                >
                  {t('discussMinutes', { minutes })}
                </Button>
              ))}
              <Button type="button" variant="secondary" onClick={() => setShowDiscussOptions(false)}>
                {t('cancel')}
              </Button>
            </div>
          </div>
        ) : null}

        <div className="flex flex-wrap justify-end gap-3 pt-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            {t('close')}
          </Button>
          {canCancel && !canRespond ? (
            <Button type="button" variant="destructive" disabled={submitting} onClick={cancelMeeting}>
              {t('cancelMeeting')}
            </Button>
          ) : null}
          {canRespond && !showDiscussOptions ? (
            <>
              <Button type="button" variant="destructive" disabled={submitting} onClick={() => respond('declined')}>
                {t('decline')}
              </Button>
              {block.status === 'pending' ? (
                <Button
                  type="button"
                  variant="secondary"
                  disabled={submitting}
                  onClick={() => setShowDiscussOptions(true)}
                >
                  {t('discuss')}
                </Button>
              ) : null}
              <Button type="button" disabled={submitting} onClick={() => respond('approved')}>
                {t('approve')}
              </Button>
            </>
          ) : null}
        </div>
      </div>
    </Modal>
  );
}
