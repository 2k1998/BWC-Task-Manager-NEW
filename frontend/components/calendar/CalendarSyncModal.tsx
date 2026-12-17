'use client';

import { useCallback, useEffect, useState } from 'react';
import { useTranslations } from 'next-intl';
import { toast } from 'sonner';
import { Badge, Button, Input, Modal, Select } from '@/components/ui';
import apiClient from '@/lib/apiClient';
import { getErrorMessage } from '@/lib/errorHandler';
import type { CalendarConnection } from '@/lib/types';

interface CalendarSyncModalProps {
  /** Mount only while open — state resets by remounting. */
  onClose: () => void;
  onChanged: () => void;
}

const PROVIDER_OPTIONS = ['Google', 'Outlook', 'Apple', 'Other'];

export default function CalendarSyncModal({ onClose, onChanged }: CalendarSyncModalProps) {
  const t = useTranslations('Calendar');
  const [connections, setConnections] = useState<CalendarConnection[]>([]);
  const [feedUrl, setFeedUrl] = useState('');
  const [provider, setProvider] = useState(PROVIDER_OPTIONS[0]);
  const [icsUrl, setIcsUrl] = useState('');
  const [showTitles, setShowTitles] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [syncingId, setSyncingId] = useState<string | null>(null);

  const fetchData = useCallback(async () => {
    try {
      const [connectionsRes, feedRes] = await Promise.all([
        apiClient.get('/calendar/connections'),
        apiClient.get('/calendar/feed-link'),
      ]);
      setConnections(connectionsRes.data?.connections || []);
      setFeedUrl(feedRes.data?.feed_url || '');
    } catch {
      setConnections([]);
    }
  }, []);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!icsUrl.trim()) {
      toast.error(t('icsUrlRequired'));
      return;
    }
    try {
      setSubmitting(true);
      const res = await apiClient.post('/calendar/connections', {
        provider_label: provider,
        ics_url: icsUrl.trim(),
        visibility_mode: showTitles ? 'show_titles' : 'busy_only',
      });
      if (res.data?.last_sync_error) {
        toast.warning(t('connectedWithError', { error: res.data.last_sync_error }));
      } else {
        toast.success(t('toastConnected'));
      }
      setIcsUrl('');
      await fetchData();
      onChanged();
    } catch (err) {
      toast.error(getErrorMessage(err, t('failedConnect')));
    } finally {
      setSubmitting(false);
    }
  };

  const handleSync = async (connectionId: string) => {
    try {
      setSyncingId(connectionId);
      await apiClient.post(`/calendar/connections/${connectionId}/sync`);
      toast.success(t('toastSynced'));
      await fetchData();
      onChanged();
    } catch (err) {
      toast.error(getErrorMessage(err, t('failedSync')));
    } finally {
      setSyncingId(null);
    }
  };

  const handleRemove = async (connectionId: string) => {
    try {
      await apiClient.delete(`/calendar/connections/${connectionId}`);
      toast.success(t('toastRemoved'));
      await fetchData();
      onChanged();
    } catch (err) {
      toast.error(getErrorMessage(err, t('failedRemove')));
    }
  };

  const handleToggleVisibility = async (connection: CalendarConnection) => {
    try {
      await apiClient.patch(`/calendar/connections/${connection.id}`, {
        visibility_mode: connection.visibility_mode === 'busy_only' ? 'show_titles' : 'busy_only',
      });
      await fetchData();
      onChanged();
    } catch (err) {
      toast.error(getErrorMessage(err, t('failedUpdate')));
    }
  };

  const copyFeedUrl = async () => {
    try {
      await navigator.clipboard.writeText(feedUrl);
      toast.success(t('toastFeedCopied'));
    } catch {
      toast.error(t('failedCopy'));
    }
  };

  return (
    <Modal isOpen onClose={onClose} title={t('syncCalendar')}>
      <div className="space-y-6">
        <div className="space-y-3">
          <h3 className="text-sm font-semibold text-gray-900">{t('connectExternal')}</h3>
          <p className="text-xs text-gray-500">{t('connectHelp')}</p>
          <ul className="text-xs text-gray-500 list-disc pl-4 space-y-1">
            <li>{t('helpGoogle')}</li>
            <li>{t('helpOutlook')}</li>
            <li>{t('helpApple')}</li>
          </ul>
          <form onSubmit={handleAdd} className="space-y-3">
            <Select
              label={t('provider')}
              value={provider}
              onChange={(e) => setProvider(e.target.value)}
              options={PROVIDER_OPTIONS.map((p) => ({ value: p, label: p }))}
            />
            <Input
              label={t('icsUrl')}
              value={icsUrl}
              onChange={(e) => setIcsUrl(e.target.value)}
              placeholder="https://calendar.google.com/calendar/ical/..."
            />
            <label className="flex items-center gap-2 text-sm text-gray-700">
              <input
                type="checkbox"
                checked={showTitles}
                onChange={(e) => setShowTitles(e.target.checked)}
                className="accent-[#D1AE62]"
              />
              {t('showTitlesLabel')}
            </label>
            <p className="text-xs text-gray-500">{t('busyOnlyHint')}</p>
            <Button type="submit" disabled={submitting}>
              {submitting ? t('connecting') : t('connect')}
            </Button>
          </form>
        </div>

        {connections.length > 0 && (
          <div className="space-y-2">
            <h3 className="text-sm font-semibold text-gray-900">{t('connectedCalendars')}</h3>
            {connections.map((connection) => (
              <div key={connection.id} className="border border-gray-200 rounded-md p-3 space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="text-sm font-medium text-gray-900">{connection.provider_label}</span>
                    <Badge color={connection.last_sync_error ? 'red' : 'green'}>
                      {connection.last_sync_error ? t('syncError') : t('syncOk')}
                    </Badge>
                  </div>
                  <span className="text-xs text-gray-500">
                    {connection.last_synced_at
                      ? t('lastSynced', { time: new Date(connection.last_synced_at).toLocaleTimeString() })
                      : t('neverSynced')}
                  </span>
                </div>
                {connection.last_sync_error ? (
                  <p className="text-xs text-red-600">{connection.last_sync_error}</p>
                ) : null}
                <div className="flex flex-wrap gap-2">
                  <Button
                    type="button"
                    size="sm"
                    variant="secondary"
                    disabled={syncingId === connection.id}
                    onClick={() => handleSync(connection.id)}
                  >
                    {syncingId === connection.id ? t('syncing') : t('syncNow')}
                  </Button>
                  <Button type="button" size="sm" variant="secondary" onClick={() => handleToggleVisibility(connection)}>
                    {connection.visibility_mode === 'busy_only' ? t('switchToTitles') : t('switchToBusy')}
                  </Button>
                  <Button type="button" size="sm" variant="destructive" onClick={() => handleRemove(connection.id)}>
                    {t('remove')}
                  </Button>
                </div>
              </div>
            ))}
          </div>
        )}

        <div className="space-y-2 border-t border-gray-200 pt-4">
          <h3 className="text-sm font-semibold text-gray-900">{t('yourBwcFeed')}</h3>
          <p className="text-xs text-gray-500">{t('feedHelp')}</p>
          <div className="flex items-center gap-2">
            <input
              readOnly
              value={feedUrl}
              className="flex-1 border border-gray-200 rounded-md px-3 py-2 text-xs text-gray-600 bg-gray-50 truncate"
            />
            <Button type="button" size="sm" variant="secondary" onClick={copyFeedUrl}>
              {t('copy')}
            </Button>
          </div>
        </div>

        <div className="flex justify-end">
          <Button type="button" variant="secondary" onClick={onClose}>
            {t('close')}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
