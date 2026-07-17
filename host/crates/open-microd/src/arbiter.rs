// SPDX-FileCopyrightText: 2026 Open Micro Contributors
// SPDX-License-Identifier: Apache-2.0

use open_micro_protocol::{ClientKind, HOST_LEASE_SECONDS, HostState};
use std::collections::BTreeMap;

pub const SLOT_COUNT: usize = 6;
pub const STALE_AFTER_MS: u64 = HOST_LEASE_SECONDS * 1_000;
pub const DONE_FOR_MS: u64 = 4_000;

#[derive(Clone, Debug)]
pub struct Client {
    pub id: String,
    pub label: String,
    pub kind: ClientKind,
    pub state: HostState,
    pub detail: Option<String>,
    pub slot: Option<u8>,
    pub subscribed: bool,
    pub last_seen_ms: u64,
    pub last_active_order: u64,
    pub done_until_ms: Option<u64>,
}

#[derive(Debug, Default)]
pub struct Arbiter {
    clients: BTreeMap<String, Client>,
    slots: [Option<String>; SLOT_COUNT],
    selected: Option<String>,
    activity_order: u64,
}

impl Arbiter {
    pub fn register(
        &mut self,
        id: String,
        label: String,
        kind: ClientKind,
        now_ms: u64,
    ) -> Option<u8> {
        self.activity_order = self.activity_order.wrapping_add(1);
        let is_agent = kind == ClientKind::Agent;
        if let Some(client) = self.clients.get_mut(&id) {
            client.label = label;
            client.kind = kind;
            client.last_seen_ms = now_ms;
            client.last_active_order = self.activity_order;
            if !is_agent {
                if let Some(slot) = client.slot.take() {
                    self.slots[usize::from(slot)] = None;
                }
            }
        } else {
            self.clients.insert(
                id.clone(),
                Client {
                    id: id.clone(),
                    label,
                    kind,
                    state: HostState::Idle,
                    detail: None,
                    slot: None,
                    subscribed: false,
                    last_seen_ms: now_ms,
                    last_active_order: self.activity_order,
                    done_until_ms: None,
                },
            );
        }
        if is_agent {
            self.ensure_slot(&id);
        } else {
            self.fill_free_slots();
        }
        self.clients.get(&id).and_then(|client| client.slot)
    }

    pub fn unregister(&mut self, id: &str) -> Option<u8> {
        let client = self.clients.remove(id)?;
        if let Some(slot) = client.slot {
            self.slots[usize::from(slot)] = None;
        }
        if self.selected.as_deref() == Some(id) {
            self.selected = None;
        }
        self.fill_free_slots();
        client.slot
    }

    pub fn heartbeat(&mut self, id: &str, now_ms: u64) -> bool {
        let Some(client) = self.clients.get_mut(id) else {
            return false;
        };
        client.last_seen_ms = now_ms;
        true
    }

    pub fn set_state(
        &mut self,
        id: &str,
        state: HostState,
        detail: Option<String>,
        now_ms: u64,
    ) -> Option<u8> {
        self.activity_order = self.activity_order.wrapping_add(1);
        let client = self.clients.get_mut(id)?;
        if client.kind != ClientKind::Agent {
            return None;
        }
        client.state = state;
        client.detail = detail;
        client.last_seen_ms = now_ms;
        client.last_active_order = self.activity_order;
        client.done_until_ms = (state == HostState::Done).then_some(now_ms + DONE_FOR_MS);
        self.ensure_slot(id);
        self.clients.get(id).and_then(|client| client.slot)
    }

    pub fn subscribe(&mut self, id: &str, enabled: bool, now_ms: u64) -> bool {
        let Some(client) = self.clients.get_mut(id) else {
            return false;
        };
        client.subscribed = enabled;
        client.last_seen_ms = now_ms;
        true
    }

    pub fn tick(&mut self, now_ms: u64) -> Vec<(String, Option<u8>)> {
        let mut changes = Vec::new();
        let done: Vec<String> = self
            .clients
            .values()
            .filter(|client| client.done_until_ms.is_some_and(|until| until <= now_ms))
            .map(|client| client.id.clone())
            .collect();
        for id in done {
            if let Some(client) = self.clients.get_mut(&id) {
                client.state = HostState::Idle;
                client.done_until_ms = None;
                changes.push((id, client.slot));
            }
        }
        let stale: Vec<String> = self
            .clients
            .values()
            .filter(|client| now_ms.saturating_sub(client.last_seen_ms) >= STALE_AFTER_MS)
            .map(|client| client.id.clone())
            .collect();
        for id in stale {
            changes.push((id.clone(), self.unregister(&id)));
        }
        changes
    }

    pub fn select_slot(&mut self, slot: u8) -> Option<&Client> {
        let id = self.slots.get(usize::from(slot))?.as_ref()?.clone();
        self.selected = Some(id.clone());
        self.clients.get(&id)
    }

    pub fn routed_client(&self) -> Option<&Client> {
        if let Some(selected) = self.selected.as_ref().and_then(|id| self.clients.get(id)) {
            return Some(selected);
        }
        self.clients
            .values()
            .filter(|client| client.slot.is_some())
            .max_by_key(|client| client.last_active_order)
    }

    pub fn client(&self, id: &str) -> Option<&Client> {
        self.clients.get(id)
    }
    pub fn clients(&self) -> impl Iterator<Item = &Client> {
        self.clients.values()
    }
    pub fn selected(&self) -> Option<&str> {
        self.selected.as_deref()
    }
    pub fn slot_client(&self, slot: u8) -> Option<&Client> {
        self.slots
            .get(usize::from(slot))?
            .as_ref()
            .and_then(|id| self.clients.get(id))
    }

    fn ensure_slot(&mut self, id: &str) {
        if self
            .clients
            .get(id)
            .and_then(|client| client.slot)
            .is_some()
        {
            return;
        }
        if let Some(free) = self.slots.iter().position(Option::is_none) {
            self.assign(id, free as u8);
            return;
        }
        let victim = self
            .clients
            .values()
            .filter(|client| client.slot.is_some())
            .filter(|client| {
                matches!(
                    client.state,
                    HostState::Idle | HostState::Done | HostState::Error
                )
            })
            .min_by_key(|client| (eviction_tier(client.state), client.last_active_order))
            .map(|client| (client.id.clone(), client.slot.expect("filtered slot")));
        if let Some((victim, slot)) = victim {
            if let Some(client) = self.clients.get_mut(&victim) {
                client.slot = None;
            }
            if self.selected.as_deref() == Some(&victim) {
                self.selected = None;
            }
            self.assign(id, slot);
        }
    }

    fn assign(&mut self, id: &str, slot: u8) {
        self.slots[usize::from(slot)] = Some(id.to_owned());
        if let Some(client) = self.clients.get_mut(id) {
            client.slot = Some(slot);
        }
    }

    fn fill_free_slots(&mut self) {
        let mut waiting: Vec<_> = self
            .clients
            .values()
            .filter(|client| client.slot.is_none() && client.kind == ClientKind::Agent)
            .map(|client| (client.last_active_order, client.id.clone()))
            .collect();
        waiting.sort_by_key(|item| std::cmp::Reverse(item.0));
        for (_, id) in waiting {
            let Some(free) = self.slots.iter().position(Option::is_none) else {
                break;
            };
            self.assign(&id, free as u8);
        }
    }
}

fn eviction_tier(state: HostState) -> u8 {
    match state {
        HostState::Idle | HostState::Done => 0,
        HostState::Error => 1,
        _ => 2,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn register(arbiter: &mut Arbiter, id: usize, now: u64) -> Option<u8> {
        arbiter.register(
            format!("c{id}"),
            format!("Client {id}"),
            ClientKind::Agent,
            now,
        )
    }

    #[test]
    fn six_slots_evict_oldest_idle() {
        let mut arbiter = Arbiter::default();
        for id in 0..6 {
            assert_eq!(register(&mut arbiter, id, id as u64), Some(id as u8));
        }
        assert_eq!(register(&mut arbiter, 6, 10), Some(0));
        assert_eq!(arbiter.client("c0").unwrap().slot, None);
    }

    #[test]
    fn active_clients_are_never_evicted() {
        let mut arbiter = Arbiter::default();
        for id in 0..6 {
            register(&mut arbiter, id, 0);
            arbiter.set_state(&format!("c{id}"), HostState::Running, None, id as u64);
        }
        assert_eq!(register(&mut arbiter, 6, 10), None);
        assert_eq!(
            arbiter
                .clients()
                .filter(|client| client.slot.is_some())
                .count(),
            6
        );
    }

    #[test]
    fn heartbeat_expiry_and_done_transition() {
        let mut arbiter = Arbiter::default();
        register(&mut arbiter, 0, 0);
        arbiter.set_state("c0", HostState::Done, None, 1);
        arbiter.heartbeat("c0", 3_999);
        arbiter.tick(4_001);
        assert_eq!(arbiter.client("c0").unwrap().state, HostState::Idle);
        arbiter.tick(19_000);
        assert!(arbiter.client("c0").is_none());
    }

    #[test]
    fn non_agents_cannot_claim_slots_through_state_updates() {
        let mut arbiter = Arbiter::default();
        assert_eq!(
            arbiter.register(
                "producer".into(),
                "Producer".into(),
                ClientKind::Producer,
                0,
            ),
            None
        );
        assert_eq!(
            arbiter.set_state("producer", HostState::Running, None, 1),
            None
        );
        assert_eq!(arbiter.client("producer").unwrap().slot, None);
        assert_eq!(arbiter.client("producer").unwrap().state, HostState::Idle);
    }
}
