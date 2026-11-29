import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { nacionalApi, type Human } from "./nacionalApi";

/** Decisiones humanas sobre experiencia y la etiqueta visible que producen. */
const decisions: { code: string; observation: string; action: string; label: string }[] = [
  {
    code: "no_requirement",
    observation: "no_experience_requirement_found",
    action: "Confirmo que no exige experiencia",
    label: "Favorable — confirmado por revisión humana",
  },
  {
    code: "requirement",
    observation: "experience_requirement_found",
    action: "Confirmo que exige experiencia",
    label: "Experiencia exigida — confirmada por revisión humana",
  },
  {
    code: "undetermined",
    observation: "undetermined",
    action: "No se pudo determinar; conservar incertidumbre",
    label: "Incertidumbre confirmada por revisión humana",
  },
];

/**
 * Cambia la etiqueta visible registrando una revisión humana (mecanismo nacional existente).
 * Nunca edita el resultado del clasificador ni el MPNE; si ya hay una conclusión distinta,
 * la sustituye de forma explícita y la anterior queda en el historial.
 */
export function LabelEditor({
  processKey,
  human,
  onDone,
}: {
  processKey: string;
  human: Human;
  onDone?: () => void;
}) {
  const client = useQueryClient();
  const [choice, setChoice] = useState("");
  const [note, setNote] = useState("");
  const [evidence, setEvidence] = useState("");
  const current = decisions.find((d) => d.observation === human.experience);
  const selected = decisions.find((d) => d.code === choice);
  const replaces = !!current && !!selected && current.code !== selected.code;
  const repeats = !!current && current.code === choice && !note.trim() && !evidence.trim();
  const save = useMutation({
    mutationFn: () =>
      nacionalApi.review(processKey, {
        experience: choice,
        note,
        evidence: evidence.trim() ? [evidence.trim()] : [],
        supersede: replaces,
      }),
    onSuccess: () => {
      setChoice("");
      setNote("");
      setEvidence("");
      void client.invalidateQueries({ queryKey: ["nacional"] });
      onDone?.();
    },
  });
  return (
    <form
      className="card"
      aria-label={`Cambiar etiqueta de ${processKey}`}
      onSubmit={(event) => {
        event.preventDefault();
        if (choice && !repeats && !save.isPending) save.mutate();
      }}
    >
      <h2>Cambiar etiqueta de hallazgo</h2>
      <p className="small">
        Etiqueta humana vigente: {current ? current.label : "ninguna"}. Se registra como revisión
        humana con historial; el estado formal del clasificador no cambia y el MPNE no se actualiza.
      </p>
      <fieldset>
        <legend>Mi conclusión sobre experiencia</legend>
        {decisions.map((d) => (
          <label key={d.code} style={{ display: "block" }}>
            <input
              type="radio"
              name={`decision-${processKey}`}
              value={d.code}
              checked={choice === d.code}
              onChange={() => setChoice(d.code)}
            />{" "}
            {d.action} → <em>{d.label}</em>
          </label>
        ))}
      </fieldset>
      <label>
        Observación (opcional)
        <textarea
          rows={2}
          maxLength={5000}
          value={note}
          onChange={(e) => setNote(e.target.value)}
        />
      </label>
      <label>
        Evidencia: documento y página (opcional)
        <input value={evidence} onChange={(e) => setEvidence(e.target.value)} />
      </label>
      {replaces && (
        <p className="notice" role="note">
          Sustituye tu conclusión anterior («{current.label}»). La anterior queda en el historial.
        </p>
      )}
      {repeats && (
        <p className="small" role="note">
          Ya es tu conclusión vigente; agregue una observación o evidencia para registrarla de
          nuevo.
        </p>
      )}
      <button className="btn primary" disabled={!choice || repeats || save.isPending}>
        {replaces ? "Sustituir conclusión" : "Registrar conclusión"}
      </button>{" "}
      {onDone && (
        <button type="button" className="btn" onClick={onDone}>
          Cancelar
        </button>
      )}
      {save.isError && <p role="alert">{save.error.message}</p>}
    </form>
  );
}
