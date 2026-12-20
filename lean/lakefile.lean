import Lake
open Lake DSL

package sxgc

lean_lib Sxgc
lean_lib SxgcBuild
lean_lib SxgcBounds
lean_lib SxgcPhi

@[default_target]
lean_exe sxgctest where
  root := `Main

lean_exe dbg where
  root := `Debug
lean_lib LM
lean_lib LowerBound
lean_lib SxgcNodup
lean_lib SxgcRunEdge
lean_lib SxgcSeam

lean_lib SxgcRevival
lean_lib SxgcChiMono

lean_lib SxgcUniDelim

-- Cyclic-stream inversion and periodic-class emission (additive registration).
lean_lib PiWall
@[default_target]
lean_lib PiWallEval
@[default_target]
lean_lib PiWallAxioms

-- PROB-CHI: the verifier that makes a hash-trusted chi certain.
lean_lib ProbChi

lean_lib PfpRunConcat

lean_lib PfpRangeDecomp

lean_lib PfpLift
lean_lib PfpLevels
lean_lib PfpEnd

-- m20's document accumulator: the DocAcc merge laws and `dtop` correctness.
lean_lib PfpDocAcc

lean_lib PfpGridAlgebra
lean_lib ChiFirstTouch
-- Route fixed-grant slot-capacity clamp and fit-only arithmetic obstruction.
lean_lib RouteCapacity
-- Parallel View source-stripe cut partition invariant.
lean_lib ViewScatter

-- Compressed chi witness chunk mark-bound invariant.
lean_lib ChiWitnessChunks

-- Compressed chi chunk window-projection and merge-disjointness invariants.
lean_lib ChiWitnessMerge

-- Compressed chi sealed-fragment append raw-multiplicity invariants.
lean_lib ChiWitnessAppend

-- Private W19 append-only repair-history prefix invariant.
lean_lib RepairLedger

-- Private W21 paged Route directory page-index/window invariants.
lean_lib PagedRouteDirectory

-- Private W28 lexical-superband prefix-boundary invariants.
lean_lib LexicalSuperband

-- Private W30 shape<->radix directory partition/admission invariants.
lean_lib ShapeRadixDirectory

-- Private W32 multi-band lexical-superband local page/band invariants.
lean_lib LexicalSuperbandMultiband

-- Private W35 occurrence-rank metadata cache page/credit invariants.
lean_lib SuperbandRankCache

-- Private W86 band-local inline occurrence-routing closure/window invariants.
lean_lib BandLocalCore

-- Private W87 rank-ordered band-local fold closure/chunk-credit invariants.
lean_lib BandLocalFold

-- Private W94 inline rank-event producer/type-index/inverse-cache credit invariants.
lean_lib InlineRankEvents

-- Private W46 wide-lane credit invariants.
lean_lib WideLaneAccounting

-- W49 Wires|Run overlap queue/credit invariants.
lean_lib WiresRunOverlap
