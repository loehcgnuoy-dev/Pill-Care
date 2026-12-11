// 복약 알림: 가이드의 처방 횟수·기간으로 캘린더 파일(.ics)을 만들어, 휴대폰·PC 캘린더 알림으로 받게 합니다.
// 서버에 일정이나 기기 정보를 저장하지 않고, 사용자가 직접 캘린더에 추가합니다.

// 하루 횟수 → 기본 복용 시각 (사용자가 캘린더에서 바꿀 수 있음)
const DEFAULT_TIMES = { 1: ["09:00"], 2: ["09:00", "19:00"], 3: ["08:00", "13:00", "19:00"], 4: ["08:00", "12:00", "18:00", "22:00"] };

const pad = (n) => String(n).padStart(2, "0");
const ymd = (d) => `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}`;
const esc = (t) => String(t).replace(/[\;,]/g, (c) => `\\${c}`).replace(/\n/g, "\\n");

export function timesPerDay(card) {
  const m = String((card && card.daily_frequency) || "").match(/(\d+)/);
  return m ? Number(m[1]) : null;
}

// medication_guides → 시각별로 약을 묶은 반복 일정
export function buildReminderIcs(guide, { startDate } = {}) {
  const meds = (guide.medication_guides || []).filter((m) => m.dosage_card && timesPerDay(m.dosage_card));
  // 처방일부터 계산하되, 이미 지난 날은 빼고 오늘부터 남은 횟수만 넣음
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const prescribed = startDate ? new Date(`${startDate}T00:00:00`) : today;
  const elapsed = Math.max(0, Math.round((today - prescribed) / 86400000));
  const start = prescribed < today ? today : prescribed;
  const slots = new Map(); // "09:00|30" → [{name, days, dose}] (복용 기간이 다른 약은 따로 묶음)
  for (const m of meds) {
    const n = Math.min(timesPerDay(m.dosage_card), 4);
    const days = m.dosage_card.duration_days || 1;
    for (const t of DEFAULT_TIMES[n] || []) {
      const key = `${t}|${days}`;
      if (!slots.has(key)) slots.set(key, []);
      slots.get(key).push({ name: m.item_name, days: m.dosage_card.duration_days || 1, dose: m.dosage_card.dose_per_intake || "" });
    }
  }
  const stamp = new Date().toISOString().replace(/[-:]/g, "").replace(/\.\d+Z$/, "Z");
  const events = [...slots.entries()].map(([key, list], i) => {
    const time = key.split("|")[0];
    const [hh, mm] = time.split(":");
    const days = Math.max(...list.map((x) => x.days)) - elapsed;
    if (days <= 0) return null; // 복용 기간이 이미 끝남
    const names = list.map((x) => `${x.name}${x.dose ? ` ${x.dose}` : ""}`).join(", ");
    return [
      "BEGIN:VEVENT",
      `UID:pillcare-${guide.guide_id}-${i}@pillcare`,
      `DTSTAMP:${stamp}`,
      `DTSTART:${ymd(start)}T${hh}${mm}00`,
      "DURATION:PT10M",
      `RRULE:FREQ=DAILY;COUNT=${days}`,
      `SUMMARY:${esc(`복약 시간 (${list.length}개)`)}`,
      `DESCRIPTION:${esc(`${names}\n처방 복용법을 먼저 따르세요. 운전 중에는 확인하지 마세요.`)}`,
      "BEGIN:VALARM", "ACTION:DISPLAY", `DESCRIPTION:${esc(`복약 시간: ${names}`)}`, "TRIGGER:PT0M", "END:VALARM",
      "END:VEVENT",
    ].join("\r\n");
  });
  const live = events.filter(Boolean);
  if (!live.length) return null;
  return ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//PillCare//Reminder//KO", "CALSCALE:GREGORIAN", ...live, "END:VCALENDAR"].join("\r\n");
}

export function downloadText(text, filename, type) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = document.createElement("a");
  a.href = url; a.download = filename;
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}
