import React, { useEffect, useRef, useState } from "react";
import { Bell, BellRing, CheckCircle2, Clock, MapPin, X } from "lucide-react";
import { formatAlertType, formatTimestamp } from "../utils/formatters";
import { RiskBadge } from "./StatusViews";

export default function NotificationBell({
  notifications = [],
  unreadCount = 0,
  onMarkRead,
  onMarkAllRead,
  onInspectAlert,
  onOpenAlertCenter,
}) {
  const [open, setOpen] = useState(false);
  const panelRef = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const handleOutside = (e) => {
      if (panelRef.current && !panelRef.current.contains(e.target)) {
        setOpen(false);
      }
    };
    const handleEsc = (e) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", handleOutside);
    window.addEventListener("keydown", handleEsc);
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      window.removeEventListener("keydown", handleEsc);
    };
  }, [open]);

  const BellIcon = unreadCount > 0 ? BellRing : Bell;

  return (
    <div ref={panelRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        aria-label={`Environmental notifications (${unreadCount} unread)`}
        aria-expanded={open}
        className={`liquid-glass-pill relative inline-flex items-center justify-center p-2 transition ${
          unreadCount > 0 ? "text-[#F4B942]" : "text-[#91AAA0] hover:text-[#E8F5EF]"
        }`}
      >
        <BellIcon className="h-4 w-4" />
        {unreadCount > 0 && (
          <span className="absolute -top-1 -right-1 min-w-[18px] h-[18px] px-1 rounded-full bg-[#F06464] text-[10px] font-extrabold text-white flex items-center justify-center shadow">
            {unreadCount > 99 ? "99+" : unreadCount}
          </span>
        )}
      </button>

      {open && (
        <div className="liquid-glass-card fixed sm:absolute right-3 sm:right-0 top-14 sm:top-full sm:mt-2 w-[min(92vw,390px)] rounded-2xl border border-emerald-500/25 shadow-2xl z-[65] overflow-hidden animate-fade-in">
          <div className="flex items-center justify-between gap-2 px-4 py-3 border-b border-emerald-500/15">
            <div>
              <div className="text-xs font-bold text-[#E8F5EF] flex items-center gap-1.5">
                <span>Notification Center</span>
                {unreadCount > 0 && (
                  <span className="rounded-full bg-[#F06464]/20 border border-[#F06464]/35 px-2 py-0.5 font-mono text-[10px] text-[#F06464]">
                    {unreadCount} unread
                  </span>
                )}
              </div>
              <div className="text-[10.5px] text-[#91AAA0]">
                Location-scoped environmental & predictive alerts
              </div>
            </div>
            <div className="flex items-center gap-1.5">
              {unreadCount > 0 && onMarkAllRead && (
                <button
                  type="button"
                  onClick={() => onMarkAllRead()}
                  className="rounded-lg border border-emerald-500/25 bg-[#18C995]/15 px-2 py-1 text-[10px] font-semibold text-[#18C995] hover:bg-[#18C995]/25"
                >
                  Mark all read
                </button>
              )}
              <button
                type="button"
                aria-label="Close notifications"
                onClick={() => setOpen(false)}
                className="rounded-lg p-1 text-[#91AAA0] hover:text-[#E8F5EF]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>

          <div className="max-h-80 overflow-y-auto divide-y divide-emerald-500/10">
            {notifications.length === 0 ? (
              <div className="p-6 text-center text-xs text-[#91AAA0]">
                No notifications queued for your current filter and radius.
              </div>
            ) : (
              notifications.slice(0, 10).map((item) => {
                const al = item.alert;
                if (!al) return null;
                const typeMeta = formatAlertType(al.alert_type);
                return (
                  <div
                    key={item.id}
                    className={`p-3.5 text-xs transition ${
                      item.is_read
                        ? "opacity-75 hover:bg-emerald-500/5"
                        : "bg-emerald-500/[0.06] hover:bg-emerald-500/12"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          if (!item.is_read && onMarkRead) onMarkRead(item.id);
                          if (onInspectAlert) onInspectAlert(al);
                          setOpen(false);
                        }}
                        className="text-left flex-1 min-w-0 space-y-1"
                      >
                        <div className="flex flex-wrap items-center gap-1.5">
                          {!item.is_read && (
                            <span className="h-2 w-2 rounded-full bg-[#18C995] shrink-0" />
                          )}
                          <RiskBadge level={al.severity} />
                          <span
                            className={`rounded-full border px-1.5 py-0.5 text-[9px] font-semibold ${typeMeta.badgeClass}`}
                          >
                            {typeMeta.label}
                          </span>
                        </div>
                        <div className="font-bold text-[#E8F5EF] line-clamp-1">
                          {al.title}
                        </div>
                        <div className="flex flex-wrap items-center gap-2 text-[10.5px] text-[#91AAA0]">
                          <span className="inline-flex items-center gap-1">
                            <MapPin className="h-3 w-3 text-[#36BFC4]" />
                            {al.location_name}
                            {al.distance_km !== null && al.distance_km !== undefined
                              ? ` (${al.distance_km} km)`
                              : ""}
                          </span>
                          <span className="inline-flex items-center gap-1 font-mono">
                            <Clock className="h-3 w-3 text-[#18C995]" />
                            {formatTimestamp(al.detected_at)}
                          </span>
                        </div>
                      </button>

                      {!item.is_read && onMarkRead && (
                        <button
                          type="button"
                          title="Mark as read"
                          onClick={(e) => {
                            e.stopPropagation();
                            onMarkRead(item.id);
                          }}
                          className="rounded-lg border border-emerald-500/20 p-1 text-[#18C995] hover:bg-[#18C995]/15 shrink-0"
                        >
                          <CheckCircle2 className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>
                  </div>
                );
              })
            )}
          </div>

          <div className="px-4 py-2.5 border-t border-emerald-500/15 flex items-center justify-between">
            <span className="text-[10.5px] text-[#91AAA0]">
              Showing {Math.min(notifications.length, 10)} of {notifications.length}
            </span>
            <button
              type="button"
              onClick={() => {
                setOpen(false);
                if (onOpenAlertCenter) onOpenAlertCenter();
              }}
              className="text-xs font-bold text-[#36BFC4] hover:underline"
            >
              Open Alert Center →
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
