'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { useTranslations } from 'next-intl';
import { toast } from 'sonner';
import { Button, Badge, Modal } from '@/components/ui';
import apiClient from '@/lib/apiClient';
import { getErrorMessage } from '@/lib/errorHandler';
import type { ApprovalDecision, ApprovalRequest } from '@/lib/types';

interface ApprovalDetailModalProps {
  isOpen: boolean;
  approval: ApprovalRequest | null;
  canResolve: boolean;
  onClose: () => void;
  onResolved: () => void;
}

const DISCUSS_OPTIONS = [15, 30, 60];

function statusColor(status: string): 'yellow' | 'green' | 'red' | 'blue' | 'gray' {
  if (status === 'pending') return 'yellow';
  if (status === 'approved') return 'green';
  if (status === 'discuss') return 'blue';
  if (status === 'declined' || status === 'denied') return 'red';
  return 'gray';
}

export default function ApprovalDetailModal({
  isOpen,
  approval,
  canResolve,
  onClose,
  onResolved,
}: ApprovalDetailModalProps) {
  const t = useTranslations('Approvals');
  const router = useRouter();
  const [showDiscussOptions, setShowDiscussOptions] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  if (!approval) return null;

  const resolve = async (decision: ApprovalDecision, discussInMinutes?: number) => {
    try {
      setSubmitting(true);
      await apiClient.post(`/approvals/${approval.id}/respond`, {
        status: decision,
        discuss_in_minutes: decision === 'discuss' ? discussInMinutes ?? 30 : undefined,
      });
      if (decision === 'approved') toast.success(t('toastApproved'));
      else if (decision === 'declined') toast.success(t('toastDeclined'));
      else toast.success(t('toastDiscuss', { minutes: discussInMinutes ?? 30 }));
      onResolved();
      onClose();
    } catch (err) {
      toast.error(getErrorMessage(err, t('failedResolve')));
    } finally {
      setSubmitting(false);
      setShowDiscussOptions(false);
    }
  };

  const openChat = () => {
    if (!approval.chat_thread_id) return;
    router.push(`/chat/?thread=${encodeURIComponent(approval.chat_thread_id)}`);
  };

  const statusLabel =
    approval.status === 'discuss' && approval.discuss_in_minutes
      ? t('statusDiscussMinutes', { minutes: approval.discuss_in_minutes })
      : t(`statuses.${approval.status}` as Parameters<typeof t>[0]);

  return (
    <Modal isOpen={isOpen} onClose={onClose} title={t('detailTitle')}>
      <div className="space-y-4">
        <div className="flex items-center justify-between gap-3">
          <Badge color={statusColor(approval.status)}>{statusLabel}</Badge>
          <span className="text-xs text-gray-500">{new Date(approval.created_at).toLocaleString()}</span>
        </div>

        <div className="grid grid-cols-2 gap-4">
          <div>
            <p className="text-sm text-gray-500 mb-1">{t('requester')}</p>
            <p className="text-[15px] text-gray-800">{approval.requester_name || '—'}</p>
          </div>
          <div>
            <p className="text-sm text-gray-500 mb-1">{t('receiver')}</p>
            <p className="text-[15px] text-gray-800">{approval.receiver_name || '—'}</p>
          </div>
        </div>

        <div>
          <p className="text-sm text-gray-500 mb-1">{t('type')}</p>
          <p className="text-[15px] text-gray-800">{approval.request_type}</p>
        </div>

        <div>
          <p className="text-sm text-gray-500 mb-1">{t('title')}</p>
          <p className="text-[15px] text-gray-800 font-medium">{approval.title}</p>
        </div>

        <div>
          <p className="text-sm text-gray-500 mb-1">{t('description')}</p>
          <p className="text-[15px] text-gray-800 whitespace-pre-wrap">
            {approval.description || t('noDescription')}
          </p>
        </div>

        {approval.response_note ? (
          <div>
            <p className="text-sm text-gray-500 mb-1">{t('responseNote')}</p>
            <p className="text-[15px] text-gray-800 whitespace-pre-wrap">{approval.response_note}</p>
          </div>
        ) : null}

        {approval.resolved_at ? (
          <p className="text-xs text-gray-500">
            {t('resolvedAt')}: {new Date(approval.resolved_at).toLocaleString()}
          </p>
        ) : null}

        {showDiscussOptions ? (
          <div className="border border-gray-200 rounded-md p-3 space-y-2">
            <p className="text-sm text-gray-700">{t('discussPrompt')}</p>
            <div className="flex flex-wrap gap-2">
              {DISCUSS_OPTIONS.map((minutes) => (
                <Button
                  key={minutes}
                  type="button"
                  variant="secondary"
                  disabled={submitting}
                  onClick={() => resolve('discuss', minutes)}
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
          {approval.chat_thread_id ? (
            <Button type="button" variant="secondary" onClick={openChat}>
              {t('openChat')}
            </Button>
          ) : null}
          <Button type="button" variant="secondary" onClick={onClose}>
            {t('close')}
          </Button>
          {canResolve && !showDiscussOptions ? (
            <>
              <Button
                type="button"
                variant="destructive"
                disabled={submitting}
                onClick={() => resolve('declined')}
              >
                {t('decline')}
              </Button>
              {approval.status === 'pending' ? (
                <Button
                  type="button"
                  variant="secondary"
                  disabled={submitting}
                  onClick={() => setShowDiscussOptions(true)}
                >
                  {t('discuss')}
                </Button>
              ) : null}
              <Button type="button" disabled={submitting} onClick={() => resolve('approved')}>
                {t('approve')}
              </Button>
            </>
          ) : null}
        </div>
      </div>
    </Modal>
  );
}
