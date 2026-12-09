import { t, tp, upFirst } from "$lib/locale";

export type Schema = Record<string, unknown>;

export type Widget =
  | { is: "object"; properties: { name: string; schema: Schema; required: boolean }[] }
  | { is: "text"; long: boolean }
  | { is: "number"; integer: boolean }
  | { is: "boolean" }
  | { is: "choice"; options: unknown[] }
  | { is: "list"; items: Schema }
  | { is: "or-none"; schema: Schema }
  | { is: "union"; key: string; options: { value: unknown; schema: Schema }[] }
  | { is: "json" };

function held(value: unknown): value is Schema {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function deref(schema: Schema, root: Schema): Schema {
  const ref = schema.$ref;
  if (typeof ref !== "string") return schema;
  const found = ref
    .replace(/^#\//, "")
    .split("/")
    .reduce<unknown>((at, key) => (held(at) ? at[key] : undefined), root);
  if (!held(found)) return {};
  const { $ref: _, ...rest } = schema;
  return deref({ ...found, ...rest }, root);
}

export function widget(given: Schema, root: Schema): Widget {
  const schema = deref(given, root);
  const alternatives = schema.oneOf ?? (schema.properties ? undefined : schema.anyOf);
  if (Array.isArray(alternatives)) {
    const none = alternatives.filter((a) => held(a) && a.const === false);
    const others = alternatives.filter((a): a is Schema => held(a) && a.const !== false);
    if (none.length === 1 && others.length === 1 && others[0]) return { is: "or-none", schema: others[0] };
    const given = alternatives.filter((a): a is Schema => held(a) && a.type !== "null");
    if (given.length === 1 && given[0] && given.length < alternatives.length) return widget(given[0], root);
    return discriminated(others, root) ?? { is: "json" };
  }
  if (Array.isArray(schema.enum)) return { is: "choice", options: schema.enum };
  switch (schema.type) {
    case "object": {
      if (!held(schema.properties)) return { is: "json" };
      const required = Array.isArray(schema.required) ? schema.required : [];
      return {
        is: "object",
        properties: Object.entries(schema.properties).map(([name, s]) => ({
          name,
          schema: held(s) ? s : {},
          required: required.includes(name),
        })),
      };
    }
    case "string":
      return { is: "text", long: schema.pattern === undefined && schema.format === undefined };
    case "integer":
    case "number":
      return { is: "number", integer: schema.type === "integer" };
    case "boolean":
      return { is: "boolean" };
    case "array":
      return held(schema.items) ? { is: "list", items: schema.items } : { is: "json" };
    default:
      return { is: "json" };
  }
}

function discriminated(alternatives: Schema[], root: Schema): Widget | null {
  const shaped = alternatives.map((a) => deref(a, root));
  const fields = shaped.map((s) => (s.type === "object" && held(s.properties) ? s.properties : null));
  const [first] = fields;
  if (!first || fields.some((f) => f === null)) return null;
  const key = Object.keys(first).find((k) => fields.every((f) => held(f?.[k]) && "const" in f[k]));
  if (key === undefined) return null;
  return {
    is: "union",
    key,
    options: shaped.map((s, i) => ({ value: (fields[i]?.[key] as Schema).const, schema: s })),
  };
}

export function chosen(shape: Extract<Widget, { is: "union" }>, value: unknown): { value: unknown; schema: Schema } {
  const at = held(value) ? value[shape.key] : undefined;
  return shape.options.find((o) => o.value === at) ?? (shape.options[0] as { value: unknown; schema: Schema });
}

export function without(schema: Schema, key: string): Schema {
  const properties = held(schema.properties) ? schema.properties : {};
  const required = Array.isArray(schema.required) ? schema.required.filter((r) => r !== key) : [];
  return { ...schema, properties: Object.fromEntries(Object.entries(properties).filter(([k]) => k !== key)), required };
}

// Policy: a list of what people wrote, each item by its `author`, is one item a person.
export function authored(shape: Widget, root: Schema): boolean {
  if (shape.is !== "list") return false;
  const item = widget(shape.items, root);
  return item.is === "object" && item.properties.some((p) => p.name === "author");
}

export function blank(schema: Schema, root: Schema): unknown {
  const shape = widget(schema, root);
  switch (shape.is) {
    case "object":
      return Object.fromEntries(shape.properties.filter((p) => p.required).map((p) => [p.name, blank(p.schema, root)]));
    case "text":
      return "";
    case "number":
      return 0;
    case "boolean":
      return false;
    case "choice":
      return shape.options[0] ?? null;
    case "list":
      return [];
    case "or-none":
      return blank(shape.schema, root);
    case "union": {
      const [first] = shape.options;
      if (!first) return null;
      return { [shape.key]: first.value, ...(blank(first.schema, root) as Record<string, unknown>) };
    }
    case "json":
      return null;
  }
}

export function kept(value: unknown, schema: Schema, root: Schema): unknown {
  const shape = widget(schema, root);
  if (shape.is === "object" && held(value)) {
    const out: Record<string, unknown> = {};
    for (const p of shape.properties) {
      if (!(p.name in value)) continue;
      const v = kept(value[p.name], p.schema, root);
      if (!p.required && v === "") continue;
      out[p.name] = v;
    }
    for (const [k, v] of Object.entries(value))
      if (!(k in out) && !shape.properties.some((p) => p.name === k)) out[k] = v;
    return out;
  }
  if (shape.is === "list" && Array.isArray(value)) return value.map((v) => kept(v, shape.items, root));
  if (shape.is === "or-none" && value !== false) return kept(value, shape.schema, root);
  if (shape.is === "union") return kept(value, chosen(shape, value).schema, root);
  return value;
}

// Policy: where a form shows every field, what is left empty is left out, an authored item
// holding nothing but its author included; a required field is kept, so that what it lacks is said.
export function pruned(value: unknown, schema: Schema, root: Schema): unknown {
  const shape = widget(schema, root);
  if (typeof value === "string") return value === "" ? undefined : value;
  if (shape.is === "list" && Array.isArray(value)) {
    const left = value.map((v) => pruned(v, shape.items, root)).filter((v) => v !== undefined);
    return left.length ? left : undefined;
  }
  if (shape.is === "or-none") return value === false ? false : pruned(value, shape.schema, root);
  if (shape.is === "union") return pruned(value, chosen(shape, value).schema, root);
  if (shape.is !== "object" || !held(value)) return value;
  const left = Object.entries(value).map(([k, v]): [string, unknown, boolean] => {
    const p = shape.properties.find((p) => p.name === k);
    return [k, p ? pruned(v, p.schema, root) : v, p?.required ?? false];
  });
  if (left.every(([k, v]) => v === undefined || k === "author")) return undefined;
  return Object.fromEntries(
    left.flatMap(([k, v, required]) => (v !== undefined ? [[k, v]] : required ? [[k, value[k]]] : [])),
  );
}

export function glimpse(value: unknown): string[] {
  if (typeof value === "string") return value.trim() ? [value.trim()] : [];
  if (Array.isArray(value)) return value.flatMap(glimpse);
  if (!held(value)) return [];
  return Object.entries(value).flatMap(([k, v]) => (k === "author" ? [] : glimpse(v)));
}

// Policy: a field goes by its name, but for those the portal words for clinicians.
const WORDED: Record<string, () => string> = {
  diagnosis: () => tp("a field", "final diagnosis"),
  warning: () => tp("a field", "possible warnings"),
  dont_miss: () => tp("a field", "must not be missed"),
  disposition: () => tp("a field", "disposition"),
  notes: () => tp("a field", "statement"),
  pattern: () => tp("a field", "match"),
  text: () => tp("a field", "own note"),
  comment: () => tp("a field", "comment"),
  answer: () => t("answer"),
};

export function fieldName(name: string): string {
  return WORDED[name]?.() ?? name.replaceAll("_", " ");
}

export function fieldLabel(name: string): string {
  const worded = WORDED[name];
  return worded ? upFirst(worded()) : name.replaceAll("_", " ");
}
