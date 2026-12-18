import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, errorText, isDemo } from '../utils/apiClient';
import type { Settings, Notification } from '../utils/apiClient';
import { formatRelativeTime } from '../utils/format';

export default function MonitoringPage() {
  const demo = isDemo();
  const [settings, setSettings] = useState<Settings>();
  const [notifications, setNotifications] = useState<Notification[]>([]);
  const [settingsError, setSettingsError] = useState('');
  const [notificationError, setNotificationError] = useState('');
  const [notice, setNotice] = useState('');
  const [saving, setSaving] = useState(false);
  const [reading, setReading] = useState<string>();
  const [notificationsLoading, setNotificationsLoading] = useState(!demo);
  useEffect(() => {
    if (demo) return;
    let alive = true;
    let busy = false;
    api.settings().then(data => { if (alive) setSettings(data); })
      .catch(e => { if (alive) setSettingsError(errorText(e)); });
    const refresh = async () => {
      if (busy) return;
      busy = true;
      try { const data = await api.notifications(); if (alive) { setNotifications(data); setNotificationError(''); } }
      catch (e) { if (alive) setNotificationError(errorText(e)); }
      finally { busy = false; if (alive) setNotificationsLoading(false); }
    };
    void refresh();
    const timer = setInterval(refresh, 15000);
    return () => { alive = false; clearInterval(timer); };
  }, [demo]);
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!settings) return;
    setSaving(true); setSettingsError(''); setNotice('');
    try { setSettings(await api.saveSettings(settings)); setNotice('Настройки сохранены'); }
    catch (e) { setSettingsError(errorText(e)); }
    finally { setSaving(false); }
  };
  const markRead = async (id: string) => {
    setReading(id); setNotificationError('');
    try {
      const updated = await api.readNotification(id);
      setNotifications(previous => previous.map(n => n.id === id ? updated : n));
    } catch (e) { setNotificationError(errorText(e)); }
    finally { setReading(undefined); }
  };
  return <main className="page management-page">
    <header className="page-heading"><div><h1>Настройки и уведомления</h1><p>Расписание мониторинга и входящие уведомления</p></div></header>
    {demo ? <p className="glass-card">Эти функции доступны в рабочем режиме. В деморежиме запросы к серверу отключены.</p> : <div className="management-grid">
      <section className="panel management-form">
        <h2 className="text-lg font-semibold mb-4">Мониторинг источников</h2>
        {settingsError && <p role="alert" className="text-error mb-3">{settingsError}</p>}
        {!settings ? settingsError ? <button className="glass-button-secondary" onClick={() => window.location.reload()}>Повторить</button> : <p role="status">Загрузка настроек…</p> :
          <form onSubmit={save} className="space-y-4">
            <fieldset disabled={saving} className="space-y-4">
              <label className="block">Интервал проверки, секунд (от 60)
                <input className="glass-input block mt-1" type="number" min={60} step={1} required value={settings.interval_seconds || ''} onChange={e => setSettings({ ...settings, interval_seconds: Number(e.target.value) })} />
              </label>
              <label className="block">Часовой пояс (IANA)
                <input className="glass-input block mt-1" required value={settings.timezone} onChange={e => setSettings({ ...settings, timezone: e.target.value })} />
              </label>
              <div className="space-y-2">
                {([{ id: 'cbr', label: 'Банк России' }, { id: 'pravo', label: 'Официальное опубликование правовых актов' }]).map(s =>
                  <label className="block" key={s.id}><input type="checkbox" checked={settings.sources.includes(s.id)} onChange={e => setSettings({ ...settings, sources: e.target.checked ? [...settings.sources, s.id] : settings.sources.filter(id => id !== s.id) })} /> {s.label}</label>
                )}
              </div>
              <label className="block"><input type="checkbox" checked={settings.notifications_enabled} onChange={e => setSettings({ ...settings, notifications_enabled: e.target.checked })} /> Уведомления внутри приложения</label>
              <button type="submit" className="glass-button-primary">{saving ? 'Сохранение…' : 'Сохранить настройки'}</button>
            </fieldset>
          </form>}
        {notice && <p role="status" className="text-success mt-3">{notice}</p>}
      </section>
      <section className="panel management-versions">
        <h2 className="text-lg font-semibold mb-4">Уведомления · непрочитано {notifications.filter(n => !n.read).length}</h2>
        {notificationError && <p role="alert" className="text-error">{notificationError}</p>}
        {notificationsLoading ? <p role="status">Загрузка уведомлений…</p> : !notificationError && !notifications.length ? <p>Уведомлений пока нет.</p> : null}
        <div className="space-y-3">{notifications.map(n => <article key={n.id} className="version-row">
          <Link className="font-semibold underline" to={'/publication/' + encodeURIComponent(n.publication_id) + (n.revision ? '?revision=' + n.revision : '')}>{n.title}</Link>
          <p className="text-secondary text-sm">{formatRelativeTime(n.created_at)} · {n.read ? 'Прочитано' : 'Новое'}</p>
          {n.reason && <p className="text-sm">{n.reason}</p>}
          {!n.read && <button disabled={reading !== undefined} onClick={() => markRead(n.id)} className="glass-button-secondary mt-2">{reading === n.id ? 'Сохранение…' : 'Отметить прочитанным'}</button>}
        </article>)}</div>
      </section>
    </div>}
  </main>;
}
