import { useEffect, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { Building2, Save } from 'lucide-react';
import { ApiError, json as request } from '../utils/apiClient';
import BackgroundBlobs from '../components/BackgroundBlobs';

interface CompanyProfile {
  name: string;
  description: string;
  work_areas: string[];
  focus_areas: string[];
  excluded_areas: string[];
  version: string;
}

const fields = [
  { key: 'name', label: 'Название компании', placeholder: 'Учебный банк', rows: 1 },
  { key: 'description', label: 'Описание деятельности', placeholder: 'Какие услуги оказывает компания и кому?', rows: 3 },
  { key: 'work_areas', label: 'Направления работы', placeholder: 'Платёжные услуги\nКредитование', rows: 3 },
  { key: 'focus_areas', label: 'Интересующие темы', placeholder: 'Формы отчётности\nСроки сдачи', rows: 3 },
  { key: 'excluded_areas', label: 'Исключаемые темы', placeholder: 'Например, выпуск памятных монет', rows: 2 },
] as const;

const empty = { name: '', description: '', work_areas: '', focus_areas: '', excluded_areas: '' };
const inputStyle = 'mt-1 w-full rounded-xl bg-white/60 px-4 py-2.5 text-sm font-normal text-dark border border-white/70 focus:outline-primary';

function lines(value: string) {
  return value.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
}

export default function ProfilePage() {
  const [draft, setDraft] = useState(empty);
  const [version, setVersion] = useState<string>();
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState('');
  const [reload, setReload] = useState(0);
  const [needsReload, setNeedsReload] = useState(false);

  function showProfile(data: CompanyProfile) {
    setVersion(data.version);
    setDraft({
      name: data.name, description: data.description,
      work_areas: data.work_areas.join('\n'), focus_areas: data.focus_areas.join('\n'),
      excluded_areas: data.excluded_areas.join('\n'),
    });
  }

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setLoading(true);
    setError('');
    setNeedsReload(false);
    request<CompanyProfile>('/profile', { signal })
      .then((data) => { if (!signal.aborted) showProfile(data); })
      .catch((cause) => {
        if (signal.aborted) return;
        setError(cause.message);
        setNeedsReload(true);
      })
      .finally(() => { if (!signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [reload]);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const profile = {
      name: draft.name.trim(), description: draft.description.trim(), version,
      work_areas: lines(draft.work_areas), focus_areas: lines(draft.focus_areas),
      excluded_areas: lines(draft.excluded_areas),
    };
    if (!profile.name || !profile.description || !profile.work_areas.length || !profile.focus_areas.length) {
      setError('Заполните название, описание, направления работы и интересующие темы.');
      return;
    }
    setSaving(true);
    setError('');
    setSaved(false);
    try {
      const data = await request<CompanyProfile>('/profile', {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(profile),
      });
      showProfile(data);
      setSaved(true);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Не удалось сохранить профиль.');
      setNeedsReload(cause instanceof ApiError && cause.status === 409);
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <BackgroundBlobs />
      <main className="max-w-3xl mx-auto px-6 py-8">
        <Link to="/" className="glass-button-secondary mb-6">← Назад к ленте</Link>
        <div className="flex items-center gap-3 mb-2">
          <Building2 className="text-primary" />
          <h1 className="text-2xl text-dark font-bold">Профиль компании</h1>
          {version && <span className="text-sm text-main">Версия {version}</span>}
        </div>
        <p className="mb-5 text-sm text-main">
          Профиль помогает определить, какие публикации относятся к компании.
          После сохранения сервер повторно проверит публикации для нового профиля. Данные передаются в GigaChat и расходуют токены. Используйте только разрешённые сведения.
        </p>
        <form className="glass-card" onSubmit={save}>
          {loading ? <p role="status">Загрузка профиля…</p> : (
            <fieldset disabled={saving || needsReload} className="grid gap-4 sm:grid-cols-2">
              {fields.map(({ key, label, placeholder, rows }) => {
                const props = {
                  name: key, placeholder, required: key !== 'excluded_areas',
                  className: inputStyle, value: draft[key],
                  onChange: (event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
                    setDraft({ ...draft, [key]: event.target.value });
                    setSaved(false);
                    setError('');
                  },
                };
                return (
                  <label key={key} className={'text-sm font-semibold text-dark ' +
                    (key === 'work_areas' || key === 'focus_areas' ? '' : 'sm:col-span-2')}>
                    {label}
                    {key === 'excluded_areas' && <span className="font-normal"> (необязательно)</span>}
                    {rows === 1 ? <input {...props} /> : <textarea {...props} rows={rows} />}
                  </label>
                );
              })}
              <p className="text-sm text-main sm:col-span-2">Каждое направление и каждую тему указывайте с новой строки.</p>
              <div className="flex flex-wrap items-center gap-3 sm:col-span-2">
                <button type="submit" className="glass-button-primary disabled:opacity-60">
                  <Save size={16} />{saving ? 'Сохранение…' : 'Сохранить профиль'}
                </button>
                {saved && <span role="status" className="text-sm text-dark">Профиль сохранён</span>}
              </div>
            </fieldset>
          )}
          {error && <p role="alert" className="mt-3 text-sm text-red-800">{error}</p>}
          {needsReload && <button type="button" className="glass-button-secondary mt-3"
            onClick={() => setReload(reload + 1)}>Загрузить актуальную версию</button>}
        </form>
      </main>
    </>
  );
}
