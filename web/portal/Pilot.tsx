import { ChartNoAxesCombined, Download } from "lucide-react";
import { snapshot } from "../pilot/math";
import { Review } from "../pilot/Review";
import type { Statement } from "./month";
import type { Unit } from "./money";
import { saveJSON } from "./export";

export function Pilot({
  data,
  unit,
  lab,
  busy,
}: {
  data: Statement;
  unit: Unit | null;
  lab: boolean;
  busy: boolean;
}) {
  const report = snapshot(data, unit, lab);
  return (
    <details className="panel pilot-tool">
      <summary>
        <ChartNoAxesCombined />
        Проверить цели пилота
      </summary>
      <div className="pilot-pair">
        <Review report={report} />
        <section>
          <h2>Как читать результат</h2>
          <p>
            Порог снижения стоимости решения составляет 10%. Доля повторов за
            семь дней не должна расти. Сопоставьте группы по типу обращений и
            проверьте полноту затрат. Малый объём наблюдений может исказить
            выводы.
          </p>
          <p>
            Счёт за обслуживание не прибавляется автоматически. В месячном счёте
            могут быть линии вне пилота. Часть затрат уже могла попасть в
            обращения.
          </p>
          <h2>Рассчитать другой сценарий</h2>
          <p>
            Сохраните сводку за {report.month} и откройте её в автономном
            калькуляторе. Можно изменить копию и проверить запас на
            дополнительные расходы.
          </p>
          <p>
            В файле есть коммерческие показатели двух групп. В него не входят
            имена, номера обращений, линии и ключи.
          </p>
          <div className="buttons">
            <button
              type="button"
              className="secondary"
              disabled={busy}
              onClick={() =>
                saveJSON("netdoctor-pilot-" + report.month + ".json", report)
              }
            >
              <Download />
              Сохранить срез
            </button>
            <a href="/portal/Pilot.html" download="Pilot.html">
              Скачать калькулятор
            </a>
          </div>
        </section>
      </div>
    </details>
  );
}
