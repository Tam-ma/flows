//! Composes the requirements `write` step's input, and reads a reply to it, with the code of one tamma-desktop release:
//! the crates this links are the ones checked out at that release's tag. See ../../README.md.
//!
//!   release-reader compose <case.json> <_system.md> <action.md>   the text the release puts in its model turn
//!   release-reader read <case.json> <reply.txt>                   what the release makes of a reply, as JSON
use std::collections::BTreeMap;

use serde_json::{json, Value};
use tamma_threads::config::role_prompts::{render, Layers};
use tamma_workflows::asked::{build, Source, SourceKind};
use tamma_workflows::requirements::{policy, stages};

fn inputs(case: &Value) -> stages::StageInputs {
    let text = |k: &str| case[k].as_str().map(str::to_owned);
    let answers: Vec<stages::AnswerRound> =
        serde_json::from_value(case["answers"].clone()).expect("answers");
    // As `driver.rs: asked_sources` lists them for a run with one message and answers by the person.
    let run = case["run_id"].as_str().expect("run_id");
    let mut sources = vec![Source {
        id: text("message_id").expect("message_id"),
        kind: SourceKind::Message,
        text: text("request").expect("request"),
    }];
    for round in &answers {
        for a in &round.answers {
            sources.push(Source {
                id: format!("{run}:{}", a.question_id),
                kind: SourceKind::Answer,
                text: a.answer.clone(),
            });
        }
    }
    stages::StageInputs {
        issue_id: text("issue_id"),
        request: text("request").expect("request"),
        clarified: text("clarified"),
        seeds: serde_json::from_value(case["seeds"].clone()).expect("seeds"),
        asked: serde_json::from_value(case["asked"].clone()).expect("asked"),
        answers,
        assumed: case["assumed"] == true,
        assumption_reason: text("assumption_reason"),
        round: 1,
        asked_items: build(&sources),
        ..Default::default()
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let file = |n: usize| std::fs::read_to_string(&args[n]).expect("a readable file");
    let case: Value = serde_json::from_str(&file(1)).expect("a JSON case");
    let inp = inputs(&case);
    match args[0].as_str() {
        "compose" => {
            let builtin = BTreeMap::from([
                ("roles/product_owner/_system".to_owned(), file(2)),
                (
                    "roles/product_owner/define-acceptance-criteria".to_owned(),
                    file(3),
                ),
            ]);
            let layers = Layers {
                builtin,
                ..Default::default()
            };
            let action = stages::prompt_action(policy::WRITE).expect("the write stage's prompt");
            let role = render(&layers, stages::PROMPT_ROLE, action).expect("a prompt that renders");
            print!("{}", stages::prompt(policy::WRITE, Some(&role), &inp));
        }
        "read" => {
            let out = stages::read_reply(policy::WRITE, &inp, Ok(file(2)));
            let open = out.document.as_deref().map(stages::open_points);
            println!(
                "{}",
                json!({"status": format!("{:?}", out.receipt.status), "retry_code": out.retry_code,
                    "retry_note": out.retry_note, "document": out.document, "open_points": open})
            );
        }
        other => panic!("unknown command {other}"),
    }
}
