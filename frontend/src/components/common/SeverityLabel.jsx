import { useTranslation } from "react-i18next";

const LEVELS = ["low", "medium", "high", "critical"];

export default function SeverityLabel({ value }) {
  const { t } = useTranslation();
  const level = LEVELS.indexOf(value);
  return (
    <span className="severity-label">
      {level >= 0 && (
        <span className="severity-scale" aria-hidden="true">
          {LEVELS.map((key, i) => (
            <span key={key} className={i <= level ? "is-filled" : undefined} />
          ))}
        </span>
      )}
      {value ? t("ruleStudio.severity." + value, value) : "—"}
    </span>
  );
}
