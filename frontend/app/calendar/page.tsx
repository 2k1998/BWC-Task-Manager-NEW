'use client';

import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { addDays, addMonths, endOfMonth, format, startOfMonth, startOfWeek } from 'date-fns';
import { useTranslations } from 'next-intl';
import ProtectedLayout from '@/components/ProtectedLayout';
import { Button, ErrorState, LoadingSkeleton, Select } from '@/components/ui';
import BookMeetingModal from '@/components/calendar/BookMeetingModal';
import CalendarSyncModal from '@/components/calendar/CalendarSyncModal';
import MonthGrid from '@/components/calendar/MonthGrid';
import ScheduleBlockModal from '@/components/calendar/ScheduleBlockModal';
import WeekGrid from '@/components/calendar/WeekGrid';
import { useAuth } from '@/context/AuthContext';
import apiClient from '@/lib/apiClient';
import { getAssignableUsers, type UserBrief } from '@/lib/api/users';
import { getErrorMessage } from '@/lib/errorHandler';
import type { ScheduleBlock, ScheduleResponse } from '@/lib/types';

type ViewMode = 'week' | 'month';

function CalendarPageContent() {
  const t = useTranslations('Calendar');
  const { user } = useAuth();
  const router = useRouter();
  const searchParams = useSearchParams();

  const [users, setUsers] = useState<UserBrief[]>([]);
  const [viewedUserId, setViewedUserId] = useState<string>('');
  const [viewMode, setViewMode] = useState<ViewMode>('week');
  const [anchorDate, setAnchorDate] = useState<Date>(new Date());
  const [schedule, setSchedule] = useState<ScheduleResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [showSyncModal, setShowSyncModal] = useState(false);
  // ?action=new opens the booking modal immediately (command palette shortcut).
  const [showBookModal, setShowBookModal] = useState(() => searchParams.get('action') === 'new');
  const [bookInitialStart, setBookInitialStart] = useState<Date | null>(null);
  const [selectedBlock, setSelectedBlock] = useState<ScheduleBlock | null>(null);
  // ?meeting_id= deep link — resolved once the schedule containing it loads.
  const pendingMeetingIdRef = useRef<string | null>(searchParams.get('meeting_id'));

  const effectiveUserId = viewedUserId || user?.id || '';
  const isViewingSelf = effectiveUserId === user?.id;

  useEffect(() => {
    if (searchParams.get('action') === 'new' || searchParams.get('meeting_id')) {
      const newUrl = new URL(window.location.href);
      newUrl.searchParams.delete('action');
      newUrl.searchParams.delete('meeting_id');
      router.replace(newUrl.pathname + newUrl.search, { scroll: false });
    }
  }, [searchParams, router]);

  useEffect(() => {
    getAssignableUsers()
      .then(setUsers)
      .catch(() => setUsers([]));
  }, []);

  const { rangeStart, rangeEnd } = useMemo(() => {
    if (viewMode === 'week') {
      const start = startOfWeek(anchorDate, { weekStartsOn: 1 });
      return { rangeStart: start, rangeEnd: addDays(start, 7) };
    }
    const start = startOfWeek(startOfMonth(anchorDate), { weekStartsOn: 1 });
    const end = addDays(endOfMonth(anchorDate), 7);
    return { rangeStart: start, rangeEnd: end };
  }, [anchorDate, viewMode]);

  const fetchSchedule = useCallback(async () => {
    if (!effectiveUserId) return;
    try {
      setLoading(true);
      setError(null);
      const response = await apiClient.get<ScheduleResponse>('/calendar/schedule', {
        params: {
          user_id: effectiveUserId,
          from_date: rangeStart.toISOString(),
          to_date: rangeEnd.toISOString(),
        },
      });
      setSchedule(response.data);
      const meetingId = pendingMeetingIdRef.current;
      if (meetingId) {
        const match = response.data.blocks.find(
          (b) => b.source === 'meeting' && b.id === meetingId
        );
        if (match) {
          pendingMeetingIdRef.current = null;
          setSelectedBlock(match);
        }
      }
    } catch (err) {
      setError(getErrorMessage(err, t('failedLoad')));
    } finally {
      setLoading(false);
    }
  }, [effectiveUserId, rangeStart, rangeEnd, t]);

  useEffect(() => {
    fetchSchedule();
  }, [fetchSchedule]);

  const goPrevious = () =>
    setAnchorDate((d) => (viewMode === 'week' ? addDays(d, -7) : addMonths(d, -1)));
  const goNext = () => setAnchorDate((d) => (viewMode === 'week' ? addDays(d, 7) : addMonths(d, 1)));
  const goToday = () => setAnchorDate(new Date());

  const rangeLabel =
    viewMode === 'week'
      ? `${format(rangeStart, 'd MMM')} – ${format(addDays(rangeStart, 6), 'd MMM yyyy')}`
      : format(anchorDate, 'MMMM yyyy');

  const handleSlotClick = (start: Date) => {
    if (start < new Date()) return;
    setBookInitialStart(start);
    setShowBookModal(true);
  };

  const legendItems: { key: string; className: string }[] = [
    { key: 'legendExternal', className: 'bg-gray-100 border-gray-300' },
    { key: 'legendMeeting', className: 'bg-[#D1AE62]/15 border-[#D1AE62]' },
    { key: 'legendPending', className: 'bg-yellow-50 border-yellow-400' },
    { key: 'legendTask', className: 'bg-orange-50 border-orange-300' },
    { key: 'legendEvent', className: 'bg-purple-50 border-purple-300' },
  ];

  return (
    <ProtectedLayout>
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h1 className="text-2xl font-bold text-gray-900">{t('pageTitle')}</h1>
          <div className="flex flex-wrap items-center gap-2">
            <Button type="button" variant="secondary" onClick={() => setShowSyncModal(true)}>
              {t('syncCalendar')}
            </Button>
            <Button
              type="button"
              onClick={() => {
                setBookInitialStart(null);
                setShowBookModal(true);
              }}
            >
              {t('bookMeeting')}
            </Button>
          </div>
        </div>

        <div className="bg-white border border-gray-200 rounded-lg p-3 flex flex-wrap items-center gap-3">
          <div className="min-w-56">
            <Select
              value={effectiveUserId}
              onChange={(e) => setViewedUserId(e.target.value)}
              options={[
                ...(user?.id
                  ? [{ value: user.id, label: `${t('myCalendar')}` }]
                  : []),
                ...users
                  .filter((u) => u.id !== user?.id)
                  .map((u) => ({
                    value: u.id,
                    label: `${u.full_name || u.email}${u.user_type ? ` (${u.user_type})` : ''}`,
                  })),
              ]}
            />
          </div>

          <div className="flex items-center gap-1">
            <Button type="button" size="sm" variant="secondary" onClick={goPrevious} aria-label={t('previous')}>
              ←
            </Button>
            <Button type="button" size="sm" variant="secondary" onClick={goToday}>
              {t('today')}
            </Button>
            <Button type="button" size="sm" variant="secondary" onClick={goNext} aria-label={t('next')}>
              →
            </Button>
          </div>

          <span className="text-sm font-medium text-gray-900">{rangeLabel}</span>

          <div className="ml-auto flex items-center border border-gray-200 rounded-md overflow-hidden">
            <button
              type="button"
              onClick={() => setViewMode('week')}
              className={`px-3 py-1.5 text-sm ${
                viewMode === 'week' ? 'bg-[#D1AE62] text-white' : 'bg-white text-gray-700 hover:bg-gray-50'
              }`}
            >
              {t('week')}
            </button>
            <button
              type="button"
              onClick={() => setViewMode('month')}
              className={`px-3 py-1.5 text-sm ${
                viewMode === 'month' ? 'bg-[#D1AE62] text-white' : 'bg-white text-gray-700 hover:bg-gray-50'
              }`}
            >
              {t('month')}
            </button>
          </div>
        </div>

        {!isViewingSelf && schedule ? (
          <p className="text-sm text-gray-600">
            {t('viewingCalendarOf', { name: schedule.user_name })} — {t('clickFreeSlotHint')}
          </p>
        ) : null}

        {loading ? (
          <LoadingSkeleton variant="card" count={1} />
        ) : error ? (
          <ErrorState message={error} onRetry={fetchSchedule} />
        ) : viewMode === 'week' ? (
          <WeekGrid
            weekStart={rangeStart}
            blocks={schedule?.blocks || []}
            onSlotClick={handleSlotClick}
            onBlockClick={setSelectedBlock}
          />
        ) : (
          <MonthGrid
            monthDate={anchorDate}
            blocks={schedule?.blocks || []}
            onDayClick={handleSlotClick}
            onBlockClick={setSelectedBlock}
          />
        )}

        <div className="flex flex-wrap items-center gap-4">
          {legendItems.map((item) => (
            <span key={item.key} className="flex items-center gap-1.5 text-xs text-gray-600">
              <span className={`inline-block w-3 h-3 rounded border ${item.className}`} />
              {t(item.key as Parameters<typeof t>[0])}
            </span>
          ))}
        </div>
      </div>

      {showSyncModal ? (
        <CalendarSyncModal onClose={() => setShowSyncModal(false)} onChanged={fetchSchedule} />
      ) : null}

      {showBookModal ? (
        <BookMeetingModal
          onClose={() => setShowBookModal(false)}
          onBooked={fetchSchedule}
          users={users}
          currentUserId={user?.id || null}
          initialTargetUserId={isViewingSelf ? null : effectiveUserId}
          initialStart={bookInitialStart}
        />
      ) : null}

      <ScheduleBlockModal
        block={selectedBlock}
        currentUserId={user?.id || null}
        onClose={() => setSelectedBlock(null)}
        onChanged={fetchSchedule}
      />
    </ProtectedLayout>
  );
}

export default function CalendarPage() {
  return (
    <Suspense
      fallback={
        <ProtectedLayout>
          <div className="p-6">
            <LoadingSkeleton variant="card" count={1} />
          </div>
        </ProtectedLayout>
      }
    >
      <CalendarPageContent />
    </Suspense>
  );
}
