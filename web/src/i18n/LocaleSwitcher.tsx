import { LOCALES, type Locale } from './index';
import { useLocale } from './LocaleProvider';

export default function LocaleSwitcher() {
  const { locale, setLocale, t } = useLocale();
  return (
    <div className="panel" data-testid="ui-locale-switch" style={{ marginBottom: 12 }}>
      <b>{t('settings.language.label')}</b>
      <div className="muted" style={{ marginTop: 6 }}>{t('settings.language.help')}</div>
      <div
        role="radiogroup"
        aria-label={t('settings.language.label')}
        style={{ marginTop: 10, display: 'flex', gap: 16, flexWrap: 'wrap' }}
      >
        {LOCALES.map((loc: Locale) => (
          <label className="check" key={loc}>
            <input
              type="radio"
              name="ui_locale"
              value={loc}
              checked={locale === loc}
              onChange={() => void setLocale(loc)}
              data-testid={`ui-locale-${loc}`}
            />
            {t(`settings.language.${loc}`)}
          </label>
        ))}
      </div>
    </div>
  );
}
