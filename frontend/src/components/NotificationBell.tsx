import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Bell } from 'lucide-react';
import { api, errorText, isDemo } from '../utils/apiClient';
import type { Notification } from '../utils/apiClient';

export default function NotificationBell() {
  const [items, setItems] = useState<Notification[]>([]);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState<string>();

  useEffect(() => {
    if (isDemo()) return;
    let alive = true;
    const load = async () => {
      try { const data = await api.notifications(); if (alive) { setItems(data); setError(''); } }
      catch (e) { if (alive) setError(errorText(e)); }
    };
    void load();
    const timer = setInterval(load, 15000);
    return () => { alive = false; clearInterval(timer); };
  }, []);

  if (isDemo()) return null;
  const unread = items.filter(n => !n.read).length;

  const markRead = async (id: string) => {
    setBusy(id); setError('');
    try { const updated = await api.readNotification(id); setItems(p => p.map(n => n.id === id ? updated : n)); }
    catch (e) { setError(errorText(e)); }
    finally { setBusy(undefined); }
  };

  return (
    <div className="relative">
      <button className="glass-button-secondary relative inline-flex items-center gap-2"
        onClick={() => setOpen(v => !v)} aria-label="Уведомления">
        <Bell size={16} />
        {unread > 0 && <span style={{ position: 'absolute', top: -6, right: -6, background: '#EF4444', color: '#fff', fontSize: 11, borderRadius: 999, minWidth: 18, height: 18, lineHeight: '18px', textAlign: 'center', padding: '0 4px' }}>{unread}</span>}
      </button>
      {open && (
        <div className="glass-card" style={{ position: 'absolute', right: 0, top: '100%', marginTop: 8, width: 340, maxHeight: 420, overflowY: 'auto', zIndex: 50 }}>
          <p style={{ fontSize: 14, fontWeight: 600, marginBottom: 8 }}>Уведомления · непрочитано {unread}</p>
          {error && <p role="alert" className="text-error" style={{ fontSize: 13 }}>{error}</p>}
          {!items.length && !error && <p className="text-secondary" style={{ fontSize: 13 }}>Уведомлений пока нет.</p>}
          {items.map(n => (
            <article key={n.id} style={{ borderBottom: '1px solid rgba(255,255,255,.5)', padding: '8px 0' }}>
              <Link style={{ fontWeight: 600, textDecoration: 'underline', fontSize: 14 }}
                to={'/publication/' + encodeURIComponent(n.publication_id) + (n.revision ? '?revision=' + n.revision : '')}
                onClick={() => setOpen(false)}>{n.title}</Link>
              <p className="text-secondary" style={{ fontSize: 12 }}>{n.read ? 'Прочитано' : 'Новое'}</p>
              {n.reason && <p style={{ fontSize: 12 }}>{n.reason}</p>}
              {!n.read && <button disabled={busy !== undefined} onClick={() => markRead(n.id)} className="glass-button-secondary" style={{ fontSize: 12, marginTop: 6 }}>{busy === n.id ? '…' : 'Отметить прочитанным'}</button>}
            </article>
          ))}
        </div>
      )}
    </div>
  );
}