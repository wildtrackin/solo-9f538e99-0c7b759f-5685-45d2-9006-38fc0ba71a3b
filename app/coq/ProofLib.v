(* -*- coq -*-
   ProofLib.v —— 异或馈线立方体判定的可复用证明库（位向量版）。

   设计原则：
     * 仅 Require Import Coq 标准库（Arith/Bool/List），不引入任何额外公理；
     * 掩码与赋值统一用 list bool（下标即通道号），位异或为 vxor，
       点乘为 dot；dot 对 vxor 的可加性由结构归纳 + 布尔穷举证明；
     * 启用/超限判定全部落在可由 vm_compute 规约的布尔计算上，
       每个生成定理以 reflexivity 闭合；
     * 矛盾判定使用通用线性组合引理 xor_span_unsat_sound，
       不含任何未完成证明占位。
*)

Require Import Coq.Arith.Arith.
Require Import Coq.Bool.Bool.
Require Import Coq.Lists.List.
Import ListNotations.

(* ------------------------------------------------------------------ *)
(* 位向量基础                                                          *)
(* ------------------------------------------------------------------ *)

Fixpoint vxor (a b : list bool) : list bool :=
  match a, b with
  | [], _ => b
  | _, [] => a
  | x :: a', y :: b' => xorb x y :: vxor a' b'
  end.

Fixpoint dot (xs mask : list bool) : bool :=
  match xs, mask with
  | [], _ => false
  | _, [] => false
  | x :: xs', m :: ms => xorb (andb x m) (dot xs' ms)
  end.

Fixpoint vweight (xs : list bool) : nat :=
  match xs with
  | [] => 0
  | b :: xs' => (if b then 1 else 0) + vweight xs'
  end.

Fixpoint all_false (m : nat) : list bool :=
  match m with 0 => [] | S m' => false :: all_false m' end.

Lemma dot_empty : forall xs, dot xs [] = false.
Proof. destruct xs; reflexivity. Qed.

Lemma dot_all_false : forall (ys : list bool) k,
  dot ys (all_false k) = false.
Proof.
  induction ys as [| y ys' IHys].
  - induction k as [| k' IHk].
    + apply dot_empty.
    + simpl. exact IHk.
  - intros k. destruct k as [| k'].
    + apply dot_empty.
    + simpl. rewrite Bool.andb_false_r.
      rewrite Bool.xorb_false_l. apply IHys.
Qed.

(* dot 对位向量异或可加：dot xs (vxor a b) = dot xs a ⊕ dot xs b。 *)
Lemma dot_vxor : forall xs a b,
  dot xs (vxor a b) = xorb (dot xs a) (dot xs b).
Proof.
  induction xs as [| x xs' IH].
  { intros a b. destruct a; destruct b; reflexivity. }
  intros a b.
  destruct a as [| ma ar].
  - destruct b as [| mb br].
    { cbn. reflexivity. }
    { cbn. set (v := xorb (x && mb) (dot xs' br)).
      change (v = (if v then true else false)).
      destruct v; reflexivity. }
  - destruct b as [| mb br].
    { cbn. set (v := xorb (x && ma) (dot xs' ar)).
      change (v = (if v then true else false)).
      destruct v; reflexivity. }
    { cbn. rewrite IH.
      destruct x; destruct ma; destruct mb;
      destruct (dot xs' ar); destruct (dot xs' br); cbn; reflexivity. }
Qed.

(* ------------------------------------------------------------------ *)
(* 约束与满足性                                                        *)
(* ------------------------------------------------------------------ *)

Definition sat_constraint (xs : list bool) (c : list bool * bool) : bool :=
  let (mask, rhs) := c in Bool.eqb (dot xs mask) rhs.

Fixpoint all_sat (xs : list bool) (cons : list (list bool * bool)) : bool :=
  match cons with
  | [] => true
  | c :: cs => andb (sat_constraint xs c) (all_sat xs cs)
  end.

Fixpoint combine_masks (coef : list bool) (masks : list (list bool))
                       : list bool :=
  match coef, masks with
  | [], _ => []
  | _, [] => []
  | c :: cs, m :: ms => if c then vxor m (combine_masks cs ms)
                        else combine_masks cs ms
  end.

Fixpoint combine_rhs (coef : list bool) (rhs : list bool) : bool :=
  match coef, rhs with
  | [], _ => false
  | _, [] => false
  | c :: cs, r :: rs => if c then xorb r (combine_rhs cs rs)
                        else combine_rhs cs rs
  end.

(* 若赋值满足全部约束，则按 coef 选取的约束右端异或等于组合掩码的点乘。 *)
Lemma combine_preserved : forall (pairs : list (list bool * bool))
                                 (coef : list bool) (xs : list bool),
  length coef = length pairs ->
  all_sat xs pairs = true ->
  dot xs (combine_masks coef (map fst pairs))
    = combine_rhs coef (map snd pairs).
Proof.
  induction pairs as [| (m, r) prs IH]; intros coef xs Hlen Hsat.
  - destruct coef; cbn; rewrite dot_empty; reflexivity.
  - destruct coef as [| c cs].
    { discriminate. }
    simpl in Hlen. apply Nat.succ_inj in Hlen.
    simpl in Hsat. apply Bool.andb_true_iff in Hsat as [Hc Hrest].
    unfold sat_constraint in Hc; simpl in Hc.
    destruct c.
    + simpl. rewrite dot_vxor.
      rewrite (Bool.eqb_true_iff (dot xs m) r) in Hc.
      rewrite Hc. f_equal.
      apply IH with (coef := cs); assumption.
    + simpl. apply IH with (coef := cs); assumption.
Qed.

(* 关键矛盾引理：线性组合给出零掩码、右端 1 时，无赋值满足全部约束。 *)
Lemma xor_span_unsat_sound :
  forall (cons : list (list bool * bool)) (coef : list bool) (m : nat),
  length coef = length cons ->
  combine_masks coef (map fst cons) = all_false m ->
  combine_rhs coef (map snd cons) = true ->
  forall xs, all_sat xs cons = false.
Proof.
  intros cons coef m Hlen Hm Hr xs.
  destruct (all_sat xs cons) eqn:E; [| reflexivity].
  exfalso.
  rewrite <- (combine_preserved cons coef xs Hlen E) in Hr.
  rewrite Hm in Hr.
  rewrite dot_all_false in Hr.
  discriminate.
Qed.

(* ------------------------------------------------------------------ *)
(* 重量不超过 p 的全部赋值枚举（重量升序，同重量字典序）                 *)
(* ------------------------------------------------------------------ *)

Fixpoint prepend_all (b : bool) (xss : list (list bool))
                     : list (list bool) :=
  match xss with
  | [] => []
  | xs :: xss' => (b :: xs) :: prepend_all b xss'
  end.

Fixpoint enum_assignments (m k : nat) : list (list bool) :=
  match m with
  | 0 => match k with 0 => [[]] | _ => [] end
  | S m' =>
      if Nat.eqb k 0 then prepend_all false (enum_assignments m' 0)
      else prepend_all false (enum_assignments m' k)
           ++ prepend_all true (enum_assignments m' (k - 1))
  end.

Fixpoint enum_up_to (m p : nat) : list (list bool) :=
  match p with
  | 0 => enum_assignments m 0
  | S p' => enum_up_to m p' ++ enum_assignments m (S p')
  end.

Fixpoint none_satisfy (xss : list (list bool))
                      (cons : list (list bool * bool)) : bool :=
  match xss with
  | [] => true
  | xs :: xss' =>
      negb (all_sat xs cons) && none_satisfy xss' cons
  end.

Definition over_limit_cert (m p : nat)
                           (cons : list (list bool * bool)) : bool :=
  none_satisfy (enum_up_to m p) cons.

(* ------------------------------------------------------------------ *)
(* 同重量下字典序最小性（true=1 大于 false=0）                          *)
(* ------------------------------------------------------------------ *)

Fixpoint lex_le (xs ys : list bool) : bool :=
  match xs, ys with
  | [], _ => true
  | _, [] => false
  | x :: xs', y :: ys' =>
      match x, y with
      (* 首个差异通道上取 1(true) 的赋值，其置 1 号升序列表字典序更小 *)
      | true, false => true
      | false, true => false
      | _, _ => lex_le xs' ys'
      end
  end.

Fixpoint lex_min_check (xss : list (list bool))
                       (cons : list (list bool * bool))
                       (z : list bool) : bool :=
  match xss with
  | [] => true
  | xs :: xss' =>
      (* 对每个同重量候选 xs：不可行，或 z 按题目字典序不大于 xs *)
      (negb (all_sat xs cons) || lex_le z xs)
      && lex_min_check xss' cons z
  end.

Definition enabled_cert (m p : nat) (cons : list (list bool * bool))
                        (z : list bool) : bool :=
  (all_sat z cons)
    && Nat.leb (vweight z) p
    (* nat 中 0-1=0，故仅在重量>0 时检查“更轻赋值均不可行”；
       重量 0 已是最小重量，无需该检查。 *)
    && (match vweight z with
        | 0 => true
        | S w' => none_satisfy (enum_up_to m w') cons
        end)
    && lex_min_check (enum_assignments m (vweight z)) cons z.
