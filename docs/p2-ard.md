# 1.0 Chua mentioned reconcile in backwards pass:

Question: So its supposed to reconcile transactions. currenlty it does a forward pass per sheet. i spoke with an accountnat he mention backward pass, meaning usually for reconcile u look at the numbers and end sum then thats enough to tell it teles, only when theres mismatch that ud look back and dig. i think the backwards yes its efficient but its also hard to design, then the ai need to think well, much stronger harness etc. or perhaps we can do a number matching from each sheet first, then just say which teles? but then the key name might be different. i wonder if we can have a p2c between p1 and p2 that reconciles the numbers first then match, then those go to the board? but then we still need to categorise the transactions...
Answer: It doesnt matter because we still have to do transaction categorization anyway (for posting part). So we can do transaction categorization first (p2) then in p3 we do reconcile using programmic, not tokens, then only when mismatch that agent triggers. IE, its still Chua's approach, just we do the trans-cat first then recon, ie posting prep then recon. 

# 2.0 When filtering should start

To think about: Where is context sifted? 

Levels of filtering: 

1. p2a turns all transactions into 2_position_map.json = 0 filtering has occured.

2. p2b extracts the transactions worth extracting and match it into desired outputs (existing: list of output fields)

  Example for p2b: 
    - mike-a: In income sheet, there is a 'Total' field. Sub-agent will make total's position=null, ie agent determines to omit it (sifted out). 
    - chua-b: The sheet with the type of payment per day (eg, mastercard on Jan-21) may be omitted and the agent only takes items from the total column. Ie, agent determines to omit it (sifted out).

Conclusion: 
  - List of output fields is VERY important in determining what p2b will extract. 
  - Other than list of output fields, system prompt and context engineering will be important to control what is extracted. 
  - p2a's list of transactions extracted act as a source of truth of what information overal has been provided by client. Will be useful for all future context engineering and data recall. 