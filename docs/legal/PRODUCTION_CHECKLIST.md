# Legal launch checklist

The application now records acceptance of the exact terms version and SHA-256 document hash. That is evidence of notice and acceptance; it is not a guarantee that any clause will be enforceable.

Before accepting Malaysian customers or making public claims, the operator must:

- replace the product-only operator wording with the exact registered legal entity name, address, notice email, and contracting entity;
- have Malaysian counsel review the Terms against the Consumer Protection Act 1999 (Act 599), including the unfair-terms and liability provisions, and set the liability cap intentionally;
- publish the Terms and Privacy Notice in the languages and form required for the intended customers, including a Bahasa Malaysia version where required;
- complete the PDPA privacy notice, processing purposes, vendor list, cross-border transfer safeguards, retention schedule, data-subject request process, and breach-response process;
- run `005_legal_terms_acceptance.sql` against every existing tenant before enabling the acceptance gate for that tenant; new organizations receive it automatically during provisioning;
- verify that a material terms change increments `TERMS_VERSION`, produces a new document hash, and forces a new acceptance;
- ensure marketing, onboarding, invoices, and support messages do not say or imply that OpenClose performs Malaysian accounting, audit, tax, bookkeeping, or statutory filing work; and
- keep a separate engagement letter and responsibility allocation whenever a qualified professional provides services to a customer.

Do not attempt to solve professional-liability risk with a single broad "we are never liable" sentence. Clear scope, truthful marketing, qualified human review, reasonable security, auditable acceptance, and a lawyer-reviewed limitation clause all matter.
