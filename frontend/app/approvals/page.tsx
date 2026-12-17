'use client';

import { Suspense, useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'next/navigation';
import { useTranslations } from 'next-intl';
import ProtectedLayout from '@/components/ProtectedLayout';
import { Badge, Button, EmptyState, ErrorState, LoadingSkeleton, Table } from '@/components/ui';
import NewApprovalRequestModal from '@/components/modals/NewApprovalRequestModal';
import ApprovalDetailModal from '@/components/modals/ApprovalDetailModal';
import { useAuth } from '@/context/AuthContext';
import apiClient from '@/lib/apiClient';
import { getErrorMessage } from '@/lib/errorHandler';
import type { ApprovalRequest, ApprovalsResponse } from '@/lib/types';

type ApprovalsTab = 'received' | 'sent';

function statusColor(status: string): 'yellow' | 'green' | 'red' | 'blue' | 'gray' {
  if (status === 'pending') return 'yellow';
  if (status === 'approved') return 'green';
  if (status === 'discuss') return 'blue';
  if (status === 'declined' || status === 'denied') return 'red';
  return 'gray';
}

function ApprovalsPageContent() {
  const t = useTranslations('Approvals');
  const { user } = useAuth();
  const searchParams = useSearchParams();
  const [sentApprovals, setSentApprovals] = useState<ApprovalRequest[]>([]);
  const [receivedApprovals, setReceivedApprovals] = useState<ApprovalRequest[]>([]);
  const [tab, setTab] = useState<ApprovalsTab>('received');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [selectedApproval, setSelectedApproval] = useState<ApprovalRequest | null>(null);
  const [deepLinkHandled, setDeepLinkHandled] = useState(false);

  const fetchApprovals = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);
      const response = await apiClient.get<ApprovalsResponse>('/approvals');
      setSentApprovals(response.data?.sent_approvals || []);
      setReceivedApprovals(response.data?.received_approvals || []);
    } catch (err) {
      setError(getErrorMessage(err, t('failedLoad')));
    } finally {
      setLoading(false);
    }
  }, [t]);

  useEffect(() => {
    fetchApprovals();
  }, [fetchApprovals]);

  // Deep-link: /approvals/?id=<uuid> opens the matching approval.
  useEffect(() => {
    if (deepLinkHandled || loading) return;
    const requestedId = searchParams.get('id');
    if (!requestedId) {
      setDeepLinkHandled(true);
      return;
    }
    const all = [...receivedApprovals, ...sentApprovals];
    const match = all.find((a) => a.id === requestedId);
    if (match) {
      setTab(receivedApprovals.some((a) => a.id === requestedId) ? 'received' : 'sent');
      setSelectedApproval(match);
    }
    setDeepLinkHandled(true);
  }, [deepLinkHandled, loading, searchParams, receivedApprovals, sentApprovals]);

  const filteredApprovals = useMemo(
    () => (tab === 'received' ? receivedApprovals : sentApprovals),
    [tab, receivedApprovals, sentApprovals]
  );

  const pendingReceivedCount = useMemo(
    () => receivedApprovals.filter((a) => a.status === 'pending' || a.status === 'discuss').length,
    [receivedApprovals]
  );

  if (loading) {
    return (
      <ProtectedLayout>
        <LoadingSkeleton variant="table" count={8} />
      </ProtectedLayout>
    );
  }

  if (error) {
    return (
      <ProtectedLayout>
        <ErrorState message={error} onRetry={fetchApprovals} />
      </ProtectedLayout>
    );
  }

  return (
    <ProtectedLayout>
      <div className="space-y-6 max-w-7xl mx-auto">
        <div className="flex items-center justify-between gap-3">
          <h1 className="text-2xl font-bold text-gray-900">{t('pageTitle')}</h1>
          <Button type="button" onClick={() => setShowCreateModal(true)}>
            {t('newRequest')}
          </Button>
        </div>

        <div className="border-b border-gray-200 flex items-center gap-2">
          <button
            type="button"
            onClick={() => setTab('received')}
            className={`px-4 py-3 text-[15px] border-b-2 flex items-center gap-2 ${
              tab === 'received' ? 'border-[#D1AE62] text-[#D1AE62]' : 'border-transparent text-gray-600 hover:text-gray-900'
            }`}
          >
            {t('received')}
            {pendingReceivedCount > 0 && (
              <span className="inline-flex items-center justify-center min-w-5 h-5 px-1.5 rounded-full bg-[#D1AE62] text-white text-xs">
                {pendingReceivedCount}
              </span>
            )}
          </button>
          <button
            type="button"
            onClick={() => setTab('sent')}
            className={`px-4 py-3 text-[15px] border-b-2 ${
              tab === 'sent' ? 'border-[#D1AE62] text-[#D1AE62]' : 'border-transparent text-gray-600 hover:text-gray-900'
            }`}
          >
            {t('sent')}
          </button>
        </div>

        {filteredApprovals.length === 0 ? (
          <EmptyState
            title={tab === 'received' ? t('noReceived') : t('noSent')}
            description={t('emptyDescription')}
          />
        ) : (
          <Table>
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-gray-50 border-b border-gray-200 text-gray-500 text-xs uppercase tracking-wider">
                  <th className="px-4 py-3 font-medium">{t('type')}</th>
                  <th className="px-4 py-3 font-medium">{t('title')}</th>
                  <th className="px-4 py-3 font-medium">{tab === 'received' ? t('requester') : t('receiver')}</th>
                  <th className="px-4 py-3 font-medium">{t('status')}</th>
                  <th className="px-4 py-3 font-medium">{t('date')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {filteredApprovals.map((approval) => (
                  <tr
                    key={approval.id}
                    className="hover:bg-gray-50 cursor-pointer"
                    onClick={() => setSelectedApproval(approval)}
                  >
                    <td className="px-4 py-3 text-[15px] text-gray-800">
                      <Badge color="blue">{approval.request_type}</Badge>
                    </td>
                    <td className="px-4 py-3 text-[15px] text-gray-900 font-medium">{approval.title}</td>
                    <td className="px-4 py-3 text-[15px] text-gray-700">
                      {tab === 'received'
                        ? approval.requester_name || approval.requester_user_id
                        : approval.receiver_name || approval.receiver_user_id}
                    </td>
                    <td className="px-4 py-3">
                      <Badge color={statusColor(approval.status)}>
                        {approval.status === 'discuss' && approval.discuss_in_minutes
                          ? t('statusDiscussMinutes', { minutes: approval.discuss_in_minutes })
                          : t(`statuses.${approval.status}` as Parameters<typeof t>[0])}
                      </Badge>
                    </td>
                    <td className="px-4 py-3 text-[13px] text-gray-500">{new Date(approval.created_at).toLocaleString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Table>
        )}
      </div>

      <NewApprovalRequestModal
        isOpen={showCreateModal}
        onClose={() => setShowCreateModal(false)}
        onSuccess={fetchApprovals}
      />

      <ApprovalDetailModal
        isOpen={Boolean(selectedApproval)}
        approval={selectedApproval}
        canResolve={Boolean(
          selectedApproval &&
            user?.id &&
            selectedApproval.receiver_user_id === user.id &&
            (selectedApproval.status === 'pending' || selectedApproval.status === 'discuss')
        )}
        onClose={() => setSelectedApproval(null)}
        onResolved={fetchApprovals}
      />
    </ProtectedLayout>
  );
}

export default function ApprovalsPage() {
  return (
    <Suspense
      fallback={
        <ProtectedLayout>
          <LoadingSkeleton variant="table" count={8} />
        </ProtectedLayout>
      }
    >
      <ApprovalsPageContent />
    </Suspense>
  );
}
