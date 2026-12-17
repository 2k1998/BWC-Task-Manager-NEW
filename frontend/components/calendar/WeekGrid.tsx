'use client';

import { addDays, format } from 'date-fns';
import type { ScheduleBlock } from '@/lib/types';
import { blockColorClasses, blocksForDay, isSameLocalDay } from './calendarUtils';

interface WeekGridProps {
  weekStart: Date;
  blocks: ScheduleBlock[];
  /** Clicking an empty slot proposes a meeting at that time. */
  onSlotClick: (start: Date) => void;
  onBlockClick: (block: ScheduleBlock) => void;
}

const HOUR_START = 7;
const HOUR_END = 21;
const HOUR_HEIGHT = 48;

export default function WeekGrid({ weekStart, blocks, onSlotClick, onBlockClick }: WeekGridProps) {
  const days = Array.from({ length: 7 }, (_, i) => addDays(weekStart, i));
  const hours = Array.from({ length: HOUR_END - HOUR_START }, (_, i) => HOUR_START + i);
  const now = new Date();

  return (
    <div className="bg-white border border-gray-200 rounded-lg overflow-hidden">
      <div className="overflow-x-auto">
        <div className="min-w-[760px]">
          {/* Day headers */}
          <div className="grid grid-cols-[56px_repeat(7,1fr)] border-b border-gray-200">
            <div />
            {days.map((day) => (
              <div
                key={day.toISOString()}
                className={`px-2 py-2 text-center border-l border-gray-100 ${
                  isSameLocalDay(day, now) ? 'bg-[#D1AE62]/10' : ''
                }`}
              >
                <p className="text-xs text-gray-500 uppercase">{format(day, 'EEE')}</p>
                <p
                  className={`text-sm font-semibold ${
                    isSameLocalDay(day, now) ? 'text-[#D1AE62]' : 'text-gray-900'
                  }`}
                >
                  {format(day, 'd MMM')}
                </p>
              </div>
            ))}
          </div>

          {/* All-day row */}
          <div className="grid grid-cols-[56px_repeat(7,1fr)] border-b border-gray-200 bg-gray-50/50">
            <div className="px-1 py-1 text-[10px] text-gray-400 text-right pr-2">all-day</div>
            {days.map((day) => {
              const { allDay } = blocksForDay(blocks, day);
              return (
                <div key={day.toISOString()} className="border-l border-gray-100 p-1 space-y-1 min-h-7">
                  {allDay.slice(0, 2).map((block) => (
                    <button
                      key={`${block.source}-${block.id}-${day.toISOString()}`}
                      type="button"
                      onClick={() => onBlockClick(block)}
                      className={`w-full text-left truncate text-[11px] border rounded px-1.5 py-0.5 ${blockColorClasses(block)}`}
                    >
                      {block.title}
                    </button>
                  ))}
                  {allDay.length > 2 ? (
                    <p className="text-[10px] text-gray-400 px-1">+{allDay.length - 2}</p>
                  ) : null}
                </div>
              );
            })}
          </div>

          {/* Timed grid */}
          <div className="grid grid-cols-[56px_repeat(7,1fr)]">
            {/* Hour gutter */}
            <div>
              {hours.map((hour) => (
                <div key={hour} className="relative border-b border-gray-100" style={{ height: HOUR_HEIGHT }}>
                  <span className="absolute -top-2 right-2 text-[10px] text-gray-400">
                    {String(hour).padStart(2, '0')}:00
                  </span>
                </div>
              ))}
            </div>

            {days.map((day) => {
              const { timed } = blocksForDay(blocks, day);
              const dayStart = new Date(day.getFullYear(), day.getMonth(), day.getDate());
              return (
                <div key={day.toISOString()} className="relative border-l border-gray-100">
                  {hours.map((hour) => (
                    <div
                      key={hour}
                      className="border-b border-gray-100 hover:bg-[#D1AE62]/5 cursor-pointer"
                      style={{ height: HOUR_HEIGHT }}
                      onClick={() => {
                        const slot = new Date(dayStart);
                        slot.setHours(hour, 0, 0, 0);
                        onSlotClick(slot);
                      }}
                    />
                  ))}

                  {timed.map((block) => {
                    const start = new Date(block.start_at);
                    const end = new Date(block.end_at);
                    const windowStart = new Date(dayStart);
                    windowStart.setHours(HOUR_START, 0, 0, 0);
                    const windowEnd = new Date(dayStart);
                    windowEnd.setHours(HOUR_END, 0, 0, 0);
                    const visibleStart = start < windowStart ? windowStart : start;
                    const visibleEnd = end > windowEnd ? windowEnd : end;
                    if (visibleEnd <= visibleStart) return null;
                    const top =
                      ((visibleStart.getTime() - windowStart.getTime()) / 3600000) * HOUR_HEIGHT;
                    const height = Math.max(
                      18,
                      ((visibleEnd.getTime() - visibleStart.getTime()) / 3600000) * HOUR_HEIGHT - 2
                    );
                    return (
                      <button
                        key={`${block.source}-${block.id}`}
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onBlockClick(block);
                        }}
                        className={`absolute left-0.5 right-0.5 border rounded px-1.5 py-0.5 text-left overflow-hidden ${blockColorClasses(block)}`}
                        style={{ top, height }}
                      >
                        <p className="text-[11px] font-medium truncate">{block.title}</p>
                        <p className="text-[10px] opacity-75 truncate">
                          {format(start, 'HH:mm')}–{format(end, 'HH:mm')}
                        </p>
                      </button>
                    );
                  })}
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
}
