'use client';

import { useEffect, useState } from 'react';
import { useTranslations } from 'next-intl';
import { toast } from 'sonner';
import { Button, Input, Modal, Select } from '@/components/ui';
import apiClient from '@/lib/apiClient';
import { useAuth } from '@/context/AuthContext';
import { getErrorMessage } from '@/lib/errorHandler';
import { getAssignableUsers, type UserBrief } from '@/lib/api/users';

interface NewApprovalRequestModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSuccess: () => void;
}

const TYPE_OPTIONS = ['General', 'Expenses', 'Task', 'Project', 'Purchase', 'Other'];

export default function NewApprovalRequestModal({ isOpen, onClose, onSuccess }: NewApprovalRequestModalProps) {
  const t = useTranslations('Approvals');
  const { user } = useAuth();
  const [users, setUsers] = useState<UserBrief[]>([]);
  const [receiverUserId, setReceiverUserId] = useState('');
  const [requestType, setRequestType] = useState(TYPE_OPTIONS[0]);
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!isOpen) return;
    getAssignableUsers()
      .then((list) => setUsers(list.filter((u) => u.id !== user?.id)))
      .catch(() => setUsers([]));
  }, [isOpen, user?.id]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!receiverUserId) {
      toast.error(t('receiverRequired'));
      return;
    }
    if (!title.trim()) {
      toast.error(t('titleRequired'));
      return;
    }
    try {
      setSubmitting(true);
      await apiClient.post('/approvals', {
        receiver_user_id: receiverUserId,
        request_type: requestType,
        title: title.trim(),
        description: description.trim() || null,
      });
      toast.success(t('toastCreated'));
      setReceiverUserId('');
      setTitle('');
      setDescription('');
      onSuccess();
      onClose();
    } catch (err) {
      toast.error(getErrorMessage(err, t('failedCreate')));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal isOpen={isOpen} onClose={onClose} title={t('newRequest')}>
      <form onSubmit={handleSubmit} className="space-y-4">
        <Select
          label={t('receiver')}
          value={receiverUserId}
          onChange={(e) => setReceiverUserId(e.target.value)}
          options={[
            { value: '', label: t('selectReceiver') },
            ...users.map((u) => ({
              value: u.id,
              label: `${u.full_name || u.email || u.id}${u.user_type ? ` (${u.user_type})` : ''}`,
            })),
          ]}
        />

        <Select
          label={t('type')}
          value={requestType}
          onChange={(e) => setRequestType(e.target.value)}
          options={TYPE_OPTIONS.map((type) => ({ value: type, label: type }))}
        />

        <Input label={`${t('title')} *`} value={title} onChange={(e) => setTitle(e.target.value)} required />

        <div>
          <label className="block text-[13px] font-medium text-gray-600 mb-1">{t('description')}</label>
          <textarea
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            rows={4}
            className="w-full border border-gray-200 rounded-md px-3 py-2 text-[15px] text-gray-800 focus:outline-none focus:ring-1 focus:ring-[#D1AE62] focus:border-[#D1AE62]"
            placeholder={t('descriptionPlaceholder')}
          />
        </div>

        <div className="flex justify-end gap-3 pt-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            {t('cancel')}
          </Button>
          <Button type="submit" disabled={submitting}>
            {submitting ? t('creating') : t('createRequest')}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
