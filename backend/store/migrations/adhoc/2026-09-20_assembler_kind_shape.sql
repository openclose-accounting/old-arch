-- 2026-09-20 — keep the assembler projection's kind vocabulary aligned with
-- closeout.py. The original domain only listed the first seven projection kinds,
-- while live close-out can also assemble questions, append notes, working notes,
-- and workflow records such as gaps. Without this additive constraint update a
-- valid fallback reply is written to orch_submitTo_user and then fails while
-- writing its required assembler details.

alter domain assembler_details_j_assembled
  drop constraint if exists assembler_details_j_assembled_check;

alter domain assembler_details_j_assembled
  add constraint assembler_details_j_assembled_check
  check (jsonb_matches_schema($json${
  "type": "array",
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["kind","ref","data","source"],
    "properties": {
      "kind":   { "enum": ["reconciliation","file_explanation","transaction","calculation",
                           "hypothesis","user_question","defect","open_question",
                           "append_note","working_note","workflow"] },
      "ref":    { "type": "object",
                  "additionalProperties": false,
                  "required": ["ref_type","ref_id"],
                  "properties": { "ref_type": { "type": "string" },
                                  "ref_id":   { "type": "string" } } },
      "data":   { "type": "object" },
      "source": { "type": "string" }
    }
  }
}$json$, value));
