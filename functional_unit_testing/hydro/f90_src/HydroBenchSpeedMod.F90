! New file (not part of FATES). Timing harness for FATES-HYDRO kernels.
! Loops over an input grid inside Fortran to exclude ctypes/Python call
! overhead, so the measured cost reflects the kernel implementation.

module HydroBenchSpeedMod
   use iso_c_binding, only : c_int
   use FatesConstantsMod, only : r8 => fates_r8
   use FatesHydroWTFMod, only : get_min_ftc_weight
   use HydroUnitWrapMod, only : wrfs, wkfs

   implicit none
   public

contains

   function bench_psi_from_th(index, n, grid, iters) result(dt)
      integer(c_int), intent(in) :: index
      integer(c_int), intent(in) :: n
      real(r8), intent(in) :: grid(n)
      integer(c_int), intent(in) :: iters
      integer :: i, it
      real(r8) :: dt, acc
      acc = 0.0_r8
      do it = 1, iters
         do i = 1, n
            acc = acc + wrfs(index)%p%psi_from_th(grid(i))
         end do
      end do
      dt = acc
   end function bench_psi_from_th

   function bench_dpsidth_from_th(index, n, grid, iters) result(dt)
      integer(c_int), intent(in) :: index
      integer(c_int), intent(in) :: n
      real(r8), intent(in) :: grid(n)
      integer(c_int), intent(in) :: iters
      integer :: i, it
      real(r8) :: dt, acc
      acc = 0.0_r8
      do it = 1, iters
         do i = 1, n
            acc = acc + wrfs(index)%p%dpsidth_from_th(grid(i))
         end do
      end do
      dt = acc
   end function bench_dpsidth_from_th

   function bench_th_from_psi(index, n, grid, iters) result(dt)
      integer(c_int), intent(in) :: index
      integer(c_int), intent(in) :: n
      real(r8), intent(in) :: grid(n)
      integer(c_int), intent(in) :: iters
      integer :: i, it
      real(r8) :: dt, acc
      acc = 0.0_r8
      do it = 1, iters
         do i = 1, n
            acc = acc + wrfs(index)%p%th_from_psi(grid(i))
         end do
      end do
      dt = acc
   end function bench_th_from_psi

   function bench_ftc_from_psi(index, n, grid, iters) result(dt)
      integer(c_int), intent(in) :: index
      integer(c_int), intent(in) :: n
      real(r8), intent(in) :: grid(n)
      integer(c_int), intent(in) :: iters
      integer :: i, it
      real(r8) :: dt, acc
      acc = 0.0_r8
      do it = 1, iters
         do i = 1, n
            acc = acc + wkfs(index)%p%ftc_from_psi(grid(i))
         end do
      end do
      dt = acc
   end function bench_ftc_from_psi

   function bench_dftcdpsi_from_psi(index, n, grid, iters) result(dt)
      integer(c_int), intent(in) :: index
      integer(c_int), intent(in) :: n
      real(r8), intent(in) :: grid(n)
      integer(c_int), intent(in) :: iters
      integer :: i, it
      real(r8) :: dt, acc
      acc = 0.0_r8
      do it = 1, iters
         do i = 1, n
            acc = acc + wkfs(index)%p%dftcdpsi_from_psi(grid(i))
         end do
      end do
      dt = acc
   end function bench_dftcdpsi_from_psi

   function bench_min_ftc_weight(index, n, grid, iters) result(dt)
      integer(c_int), intent(in) :: index
      integer(c_int), intent(in) :: n
      real(r8), intent(in) :: grid(n)
      integer(c_int), intent(in) :: iters
      integer :: i, it
      real(r8) :: dt, acc, w, dw
      acc = 0.0_r8
      do it = 1, iters
         do i = 1, n
            call get_min_ftc_weight(wkfs(index)%p%wrf%psi_min, grid(i), w, dw)
            acc = acc + w + dw
         end do
      end do
      dt = acc
   end function bench_min_ftc_weight

end module HydroBenchSpeedMod
