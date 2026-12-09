"""Send explicit local validation failures to the shared Termic Hub error dialog."""

def apply(target):
    edits={
        "frontend/panel.js":[
            ("  t(ro, en) { return this.panelLanguage === \"en\" ? en : ro; }", "  t(ro, en) { return this.panelLanguage === \"en\" ? en : ro; }\n\n  reportActionError(error,action){\n    this.dispatchEvent(new CustomEvent(\"termic-hub-action-error\",{detail:{error,action},bubbles:true,composed:true}));\n  }"),
            ("      this.setupError = this.t(\"Configurarea nu a putut fi deschisă.\",\"Could not open setup.\")+\" \"+String(e?.message||\"\");", "      this.setupError = this.t(\"Configurarea nu a putut fi deschisă.\",\"Could not open setup.\")+\" \"+String(e?.message||\"\");\n      this.reportActionError(e,[\"Deschidere configurator\",\"Open setup\"]);"),
            ("catch(e){this.setupError=String(e.message);this.render();}", "catch(e){this.setupError=String(e.message);this.reportActionError(e,[\"Toleranță confort\",\"Comfort tolerance\"]);this.render();}"),
            ("if(!selected.length){this.setupError=this.t(\"Selectează cel puțin o cameră neimportată.\",\"Select at least one room not yet imported.\");this.render();return;}", "if(!selected.length){this.setupError=this.t(\"Selectează cel puțin o cameră neimportată.\",\"Select at least one room not yet imported.\");this.reportActionError(this.setupError,[\"Import camere\",\"Import rooms\"]);this.render();return;}"),
            ("if(draft.phase===\"adjustment\"&&!request.adjusted_circuit_ids.length){message.textContent=this.t(\"Bifează debitmetrul reglat fizic.\",\"Tick the physically adjusted meter.\");return;}", "if(draft.phase===\"adjustment\"&&!request.adjusted_circuit_ids.length){message.textContent=this.t(\"Bifează debitmetrul reglat fizic.\",\"Tick the physically adjusted meter.\");this.reportActionError(message.textContent,\"journal_append\");return;}"),
            ("if(request.adjusted_circuit_ids.some(id=>!(id in readings))){message.textContent=this.t(\"Introdu debitul nou al fiecărui circuit reglat.\",\"Enter the new reading for each adjusted loop.\");return;}", "if(request.adjusted_circuit_ids.some(id=>!(id in readings))){message.textContent=this.t(\"Introdu debitul nou al fiecărui circuit reglat.\",\"Enter the new reading for each adjusted loop.\");this.reportActionError(message.textContent,\"journal_append\");return;}"),
            ("if(!draft.sourceEntity){message.textContent=this.t(\"Alege senzorul de debit.\",\"Choose a flow sensor.\");return;}", "if(!draft.sourceEntity){message.textContent=this.t(\"Alege senzorul de debit.\",\"Choose a flow sensor.\");this.reportActionError(message.textContent,\"journal_append\");return;}"),
            ("if(!draft.measurement){message.textContent=this.t(\"Începe întâi măsurarea.\",\"Start the measurement first.\");return;}", "if(!draft.measurement){message.textContent=this.t(\"Începe întâi măsurarea.\",\"Start the measurement first.\");this.reportActionError(message.textContent,\"journal_append\");return;}"),
        ],
    }
    for path,pairs in edits.items():
        file=target/path
        text=file.read_text()
        for old,new in pairs:
            if text.count(old)!=1:raise RuntimeError("Unexpected audit anchor: "+path+" "+old[:100])
            text=text.replace(old,new)
        file.write_text(text)
