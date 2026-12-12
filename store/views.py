import uuid
import os
import json
import logging
from decimal import Decimal, InvalidOperation
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.db import transaction, DatabaseError
from django.conf import settings
from django.utils.text import slugify
from django.urls import reverse
from django.http import HttpResponse
from rose_and_roots.access_control import no_direct_access
from accounts.models import *
from masters.models import *
from rose_and_roots.encryption import *
from rose_and_roots.settings import MEDIA_URL
from django.shortcuts import render
from django.db.models import Q, Avg, Min, Max
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.views.decorators.http import require_POST
from django.db.models import F
from store.models import *
from accounts.views import *
from django.utils import timezone
import time
from django.contrib.auth.decorators import login_required
from django.template.loader import render_to_string
logger = logging.getLogger(__name__)


def check_session_validity(request):
    """
    Check if user session is valid
    Used by JavaScript to detect back/forward navigation
    """
    try:
        # Always return a response, don't require authentication
        if request.user.is_authenticated:
            # Check if session flags are present
            auth_flow = request.session.get('auth_flow_completed', False)
            logout_completed = request.session.get('logout_completed', False)
            
            # If logout was completed, session is invalid
            if logout_completed:
                return JsonResponse({
                    'valid': False,
                    'authenticated': False,
                    'message': 'Session expired'
                })
            
            # Check if session is still valid (not expired)
            session_created = request.session.get('session_created_at')
            if session_created:
                current_time = time.time()
                # Session older than 30 minutes?
                if current_time - session_created > 1800:  # 30 minutes
                    return JsonResponse({
                        'valid': False,
                        'authenticated': False,
                        'message': 'Session expired'
                    })
            
            return JsonResponse({
                'valid': True,
                'authenticated': True,
                'auth_flow_completed': auth_flow,
                'role_id': request.session.get('role_id')
            })
        else:
            # User is not authenticated - this is valid for login page
            return JsonResponse({
                'valid': False,
                'authenticated': False,
                'message': 'Not authenticated',
                'redirect_to_login': False  # Don't auto-redirect
            })
    except Exception as e:
        logger.error(f"Session check error: {e}")
        return JsonResponse({
            'valid': False,
            'authenticated': False,
            'message': 'Error checking session'
        })

def shop_view(request):
    try:
        """
        Display all bouquets with filtering by occasion, category, and price range
        """
        
        # Get filter parameters - handle both single and multiple values
        category_param = request.GET.get('category', '')
        occasion_param = request.GET.get('occasion', '')
        
        # Handle category - could be comma-separated or single value
        if category_param:
            if ',' in category_param:
                selected_categories_encrypted = [x.strip() for x in category_param.split(',') if x.strip()]
            else:
                selected_categories_encrypted = [category_param.strip()]
        else:
            selected_categories_encrypted = request.GET.getlist('category')
        
        # Handle occasion - could be comma-separated or single value
        if occasion_param:
            if ',' in occasion_param:
                selected_occasions_encrypted = [x.strip() for x in occasion_param.split(',') if x.strip()]
            else:
                selected_occasions_encrypted = [occasion_param.strip()]
        else:
            selected_occasions_encrypted = request.GET.getlist('occasion')
        
        # Remove empty strings
        selected_categories_encrypted = [x for x in selected_categories_encrypted if x]
        selected_occasions_encrypted = [x for x in selected_occasions_encrypted if x]
        
        min_price = request.GET.get('min_price')
        max_price = request.GET.get('max_price')
        sort_by = request.GET.get('sort', 'popular')
        
        # ❌ REMOVE THESE DUPLICATE LINES - they were overwriting the values above!
        # selected_occasions_encrypted = request.GET.getlist('occasion')
        # selected_categories_encrypted = request.GET.getlist('category')
        # min_price = request.GET.get('min_price')
        # max_price = request.GET.get('max_price')
        # sort_by = request.GET.get('sort', 'popular')
        
        # Decrypt occasion IDs
        selected_occasions = []
        for enc_id in selected_occasions_encrypted:
            try:
                dec_id = dec(str(enc_id))
                selected_occasions.append(int(dec_id))
            except:
                pass
        
        # Decrypt category IDs
        selected_categories = []
        for enc_id in selected_categories_encrypted:
            try:
                dec_id = dec(str(enc_id))
                selected_categories.append(int(dec_id))
            except:
                pass
        
        # Base queryset - only active bouquets
        bouquets = Bouquet.objects.filter(is_active=1).select_related('category').prefetch_related('occasions', 'images')
        
        # Get featured bouquets for homepage or sidebar
        featured_bouquets = Bouquet.objects.filter(is_active=1, is_featured=1).prefetch_related('images')[:4]
        
        # Filter by occasions
        if selected_occasions:
            bouquets = bouquets.filter(occasions__id__in=selected_occasions).distinct()
        
        # Filter by categories
        if selected_categories:
            bouquets = bouquets.filter(category_id__in=selected_categories).distinct()
        
        # Filter by price range
        if min_price and max_price:
            bouquets = bouquets.filter(
                Q(price__gte=min_price) | Q(discount_price__gte=min_price),
                Q(price__lte=max_price) | Q(discount_price__lte=max_price)
            ).distinct()
        elif min_price:
            bouquets = bouquets.filter(
                Q(price__gte=min_price) | Q(discount_price__gte=min_price)
            ).distinct()
        elif max_price:
            bouquets = bouquets.filter(
                Q(price__lte=max_price) | Q(discount_price__lte=max_price)
            ).distinct()
        
        # Sorting
        if sort_by == 'price_low':
            bouquets = bouquets.order_by('price')
        elif sort_by == 'price_high':
            bouquets = bouquets.order_by('-price')
        elif sort_by == 'newest':
            bouquets = bouquets.order_by('-created_at')
        elif sort_by == 'popular':
            bouquets = bouquets.order_by('-is_featured', '-created_at')
        else:
            bouquets = bouquets.order_by('-is_featured', '-created_at')
        
        # Get price range for filter
        price_range = Bouquet.objects.filter(is_active=1).aggregate(
            min_price=Min('price'),
            max_price=Max('price')
        )
        
        # Ensure min_price and max_price are set correctly
        min_price_value = min_price if min_price else price_range['min_price']
        max_price_value = max_price if max_price else price_range['max_price']
        
        # Make sure min is less than max
        if min_price_value and max_price_value and float(min_price_value) > float(max_price_value):
            min_price_value, max_price_value = max_price_value, min_price_value
        
        # Get all occasions for filter with encrypted IDs
        occasions = Occasion.objects.filter(is_active=1).order_by('name')
        occasion_list = []
        for occasion in occasions:
            occasion.encrypted_id = enc(str(occasion.id))
            occasion_list.append(occasion)
        
        # Get all categories from parameter_master for filter
        categories = parameter_master.objects.filter(
            parameter_name='Product Categories',
            isactive=1
        ).order_by('parameter_value')

        category_list = []
        for category in categories:
            category.encrypted_id = enc(str(category.parameter_id))
            # Count bouquets in this category
            category.bouquet_count = Bouquet.objects.filter(
                category_id=category.parameter_id, 
                is_active=1
            ).count()
            category_list.append(category)
        
        # Add encrypted ID and primary image to each bouquet
        bouquet_list = []
        for bouquet in bouquets:
            # Add encrypted ID
            bouquet.encrypted_id = enc(str(bouquet.id))
            
            # Get primary image (first active image)
            primary_image = bouquet.images.filter(is_active=1).first()
            if primary_image:
                bouquet.primary_image = primary_image.image_path
            else:
                bouquet.primary_image = None
            
            # Get all images for gallery
            bouquet.all_images = bouquet.images.filter(is_active=1)
            
            # Get occasion names for display
            bouquet.occasion_names = [occ.name for occ in bouquet.occasions.all()]
            
            # Get category name for display
            bouquet.category_name = bouquet.category.parameter_value if bouquet.category else 'Uncategorized'
            
            # Add buy_now status
            bouquet.buy_now = bouquet.buy_now
            
            bouquet_list.append(bouquet)
        
        # Add images to featured bouquets
        featured_list = []
        for bouquet in featured_bouquets:
            bouquet.encrypted_id = enc(str(bouquet.id))
            primary_image = bouquet.images.filter(is_active=1).first()
            bouquet.primary_image = primary_image.image_path if primary_image else None
            featured_list.append(bouquet)
        
        # Get admin user's WhatsApp number
        admin_user = CustomUser.objects.filter(role_id=1, is_active=True).first()
        admin_whatsapp = admin_user.phone if admin_user else '918805433102'

        # Pagination
        paginator = Paginator(bouquet_list, 12)
        page_number = request.GET.get('page')
        page_obj = paginator.get_page(page_number)
        
        # Encrypt selected items for template
        selected_occasions_encrypted_list = [enc(str(id)) for id in selected_occasions]
        selected_categories_encrypted_list = [enc(str(id)) for id in selected_categories]
        
        # Calculate total active filters
        total_active_filters = len(selected_categories) + len(selected_occasions)
        if min_price or max_price:
            total_active_filters += 1
        
        context = {
            'page_obj': page_obj,
            'bouquets': page_obj.object_list,
            'featured_bouquets': featured_list,
            'occasions': occasion_list,
            'categories': category_list,
            'price_range': price_range,
            'selected_occasions': selected_occasions_encrypted_list,
            'selected_categories': selected_categories_encrypted_list,
            'min_price': min_price,
            'max_price': max_price,
            'sort_by': sort_by,
            "MEDIA_URL": settings.MEDIA_URL,
            'min_price_value': min_price_value,
            'max_price_value': max_price_value,
            'admin_whatsapp': admin_whatsapp,
            'total_active_filters': total_active_filters,
        }
        
        return render(request, 'store/shop.html', context)
    except Exception as e:
        logger.exception(f"Error in shop_view: {str(e)}")
        messages.error(request, "An error occurred while loading the shop. Please try again later.")
        return redirect('home')

# Add this new view function after shop_view
def filter_products_ajax(request):
    """
    AJAX endpoint for filtering products without page reload
    Returns JSON with rendered HTML and metadata
    """
    try:
        # ========== DEBUG: Print all GET parameters ==========
        logger.info(f"ALL GET PARAMS: {dict(request.GET)}")
        logger.info(f"REQUEST GET URL: {request.GET.urlencode()}")
        
        # ========== Handle occasion parameter (multiple formats) ==========
        selected_occasions_encrypted = []
        
        # Method 1: Try getlist (for traditional format: ?occasion=1&occasion=2)
        occasion_list = request.GET.getlist('occasion')
        logger.info(f"getlist('occasion'): {occasion_list}")
        
        # Method 2: Try getlist with brackets (for ?occasion[]=1&occasion[]=2)
        occasion_bracket_list = request.GET.getlist('occasion[]')
        logger.info(f"getlist('occasion[]'): {occasion_bracket_list}")
        
        # Method 3: Try single parameter with comma-separated values
        occasion_single = request.GET.get('occasion', '')
        logger.info(f"get('occasion'): {occasion_single}")
        
        # Combine all methods
        if occasion_list:
            for item in occasion_list:
                if item:
                    if ',' in item:
                        selected_occasions_encrypted.extend([x.strip() for x in item.split(',') if x.strip()])
                    else:
                        selected_occasions_encrypted.append(item.strip())
        elif occasion_bracket_list:
            for item in occasion_bracket_list:
                if item:
                    if ',' in item:
                        selected_occasions_encrypted.extend([x.strip() for x in item.split(',') if x.strip()])
                    else:
                        selected_occasions_encrypted.append(item.strip())
        elif occasion_single:
            if ',' in occasion_single:
                selected_occasions_encrypted = [x.strip() for x in occasion_single.split(',') if x.strip()]
            else:
                selected_occasions_encrypted = [occasion_single.strip()]
        
        # Remove duplicates and empty values
        selected_occasions_encrypted = list(set([x for x in selected_occasions_encrypted if x]))
        logger.info(f"FINAL selected_occasions_encrypted: {selected_occasions_encrypted}")
        
        # ========== Handle category parameter (multiple formats) ==========
        selected_categories_encrypted = []
        
        # Method 1: Try getlist
        category_list = request.GET.getlist('category')
        logger.info(f"getlist('category'): {category_list}")
        
        # Method 2: Try getlist with brackets
        category_bracket_list = request.GET.getlist('category[]')
        logger.info(f"getlist('category[]'): {category_bracket_list}")
        
        # Method 3: Try single parameter
        category_single = request.GET.get('category', '')
        logger.info(f"get('category'): {category_single}")
        
        # Combine all methods
        if category_list:
            for item in category_list:
                if item:
                    if ',' in item:
                        selected_categories_encrypted.extend([x.strip() for x in item.split(',') if x.strip()])
                    else:
                        selected_categories_encrypted.append(item.strip())
        elif category_bracket_list:
            for item in category_bracket_list:
                if item:
                    if ',' in item:
                        selected_categories_encrypted.extend([x.strip() for x in item.split(',') if x.strip()])
                    else:
                        selected_categories_encrypted.append(item.strip())
        elif category_single:
            if ',' in category_single:
                selected_categories_encrypted = [x.strip() for x in category_single.split(',') if x.strip()]
            else:
                selected_categories_encrypted = [category_single.strip()]
        
        # Remove duplicates and empty values
        selected_categories_encrypted = list(set([x for x in selected_categories_encrypted if x]))
        logger.info(f"FINAL selected_categories_encrypted: {selected_categories_encrypted}")
        
        # ========== Get other parameters ==========
        min_price = request.GET.get('min_price', '').strip()
        max_price = request.GET.get('max_price', '').strip()
        sort_by = request.GET.get('sort', 'popular')
        page = request.GET.get('page', 1)
        
        logger.info(f"Price range: min={min_price}, max={max_price}")
        logger.info(f"Sort: {sort_by}, Page: {page}")
        
        # ========== Decrypt occasion IDs ==========
        selected_occasions = []
        for enc_id in selected_occasions_encrypted:
            try:
                dec_id = dec(str(enc_id))
                selected_occasions.append(int(dec_id))
            except Exception as e:
                logger.warning(f"Failed to decrypt occasion ID {enc_id}: {e}")
        
        # ========== Decrypt category IDs ==========
        selected_categories = []
        for enc_id in selected_categories_encrypted:
            try:
                dec_id = dec(str(enc_id))
                selected_categories.append(int(dec_id))
            except Exception as e:
                logger.warning(f"Failed to decrypt category ID {enc_id}: {e}")
        
        logger.info(f"Decrypted - Occasions: {selected_occasions}, Categories: {selected_categories}")
        
        # ========== Base queryset ==========
        bouquets = Bouquet.objects.filter(is_active=1).select_related('category').prefetch_related('occasions', 'images')
        
        # First you apply occasion filter
        if selected_occasions:
            bouquets = bouquets.filter(occasions__id__in=selected_occasions).distinct()
            logger.info(f"After occasion filter: {bouquets.count()} bouquets")

        # THEN you apply category filter
        if selected_categories:
            bouquets = bouquets.filter(category_id__in=selected_categories).distinct()
            logger.info(f"After category filter: {bouquets.count()} bouquets")
        
        # Filter by price range
        if min_price and max_price:
            try:
                min_price_dec = Decimal(min_price)
                max_price_dec = Decimal(max_price)
                bouquets = bouquets.filter(
                    Q(price__gte=min_price_dec) | Q(discount_price__gte=min_price_dec),
                    Q(price__lte=max_price_dec) | Q(discount_price__lte=max_price_dec)
                ).distinct()
                logger.info(f"After price filter (both): {bouquets.count()} bouquets")
            except (InvalidOperation, ValueError) as e:
                logger.warning(f"Invalid price values: {e}")
        elif min_price:
            try:
                min_price_dec = Decimal(min_price)
                bouquets = bouquets.filter(
                    Q(price__gte=min_price_dec) | Q(discount_price__gte=min_price_dec)
                ).distinct()
                logger.info(f"After min price filter: {bouquets.count()} bouquets")
            except (InvalidOperation, ValueError) as e:
                logger.warning(f"Invalid min price: {e}")
        elif max_price:
            try:
                max_price_dec = Decimal(max_price)
                bouquets = bouquets.filter(
                    Q(price__lte=max_price_dec) | Q(discount_price__lte=max_price_dec)
                ).distinct()
                logger.info(f"After max price filter: {bouquets.count()} bouquets")
            except (InvalidOperation, ValueError) as e:
                logger.warning(f"Invalid max price: {e}")
        
        # Sorting
        if sort_by == 'price_low':
            bouquets = bouquets.order_by('price')
        elif sort_by == 'price_high':
            bouquets = bouquets.order_by('-price')
        elif sort_by == 'newest':
            bouquets = bouquets.order_by('-created_at')
        elif sort_by == 'popular':
            bouquets = bouquets.order_by('-is_featured', '-created_at')
        else:
            bouquets = bouquets.order_by('-is_featured', '-created_at')
        
        # ========== Build bouquet list ==========
        bouquet_list = []
        for bouquet in bouquets:
            bouquet.encrypted_id = enc(str(bouquet.id))
            
            # Get primary image
            primary_image = bouquet.images.filter(is_active=1).first()
            if primary_image:
                bouquet.primary_image = primary_image.image_path
            else:
                bouquet.primary_image = None
            
            # Get all images for gallery
            bouquet.all_images = bouquet.images.filter(is_active=1)
            
            # Get occasion names for display
            bouquet.occasion_names = [occ.name for occ in bouquet.occasions.all()]
            
            # Get category name
            bouquet.category_name = bouquet.category.parameter_value if bouquet.category else 'Uncategorized'
            
            bouquet_list.append(bouquet)
        
        # ========== Pagination ==========
        paginator = Paginator(bouquet_list, 12)
        page_obj = paginator.get_page(page)
        
        # ========== Get admin WhatsApp ==========
        admin_user = CustomUser.objects.filter(role_id=1, is_active=True).first()
        admin_whatsapp = admin_user.phone if admin_user else '918805433102'
        
        # ========== Get occasions and categories for display ==========
        occasions = Occasion.objects.filter(is_active=1).order_by('name')
        for occasion in occasions:
            occasion.encrypted_id = enc(str(occasion.id))
            
        categories = parameter_master.objects.filter(
            parameter_name='Product Categories',
            isactive=1
        ).order_by('parameter_value')
        for category in categories:
            category.encrypted_id = enc(str(category.parameter_id))
        
        price_range = Bouquet.objects.filter(is_active=1).aggregate(
            min_price=Min('price'),
            max_price=Max('price')
        )
        
        # ========== Render HTML ==========
        products_html = render_to_string('store/includes/products_grid.html', {
            'bouquets': page_obj.object_list,
            'page_obj': page_obj,
            'MEDIA_URL': settings.MEDIA_URL,
            'admin_whatsapp': admin_whatsapp,
            'request': request,
        })
        
        pagination_html = ''
        if page_obj.paginator.num_pages > 1:
            pagination_html = render_to_string('store/includes/pagination.html', {
                'page_obj': page_obj,
                'request': request,
            })
        
        active_filters_html = render_to_string('store/includes/active_filters.html', {
            'selected_occasions': selected_occasions_encrypted,
            'selected_categories': selected_categories_encrypted,
            'min_price': min_price,
            'max_price': max_price,
            'occasions': occasions,
            'categories': categories,
            'price_range': price_range,
        })
        
        # Calculate total active filters
        total_filters = len(selected_categories) + len(selected_occasions)
        if min_price or max_price:
            total_filters += 1
        
        # After filtering
        logger.info(f"FINAL bouquets count: {bouquets.count()}")
        print(f"FINAL bouquets count: {bouquets.count()}")  # Force print to console

        return JsonResponse({
            'success': True,
            'products_html': products_html,
            'pagination_html': pagination_html,
            'active_filters_html': active_filters_html,
            'total_count': page_obj.paginator.count,
            'showing_start': page_obj.start_index(),
            'showing_end': page_obj.end_index(),
            'active_filter_count': total_filters,
        })
        
    except Exception as e:
        logger.exception(f"Error in filter_products_ajax: {str(e)}")
        return JsonResponse({
            'success': False,
            'message': 'An error occurred while filtering products.'
        }, status=500)

def product_detail(request):
    """
    Display single product details with reviews
    """
    encrypted_id = request.GET.get('id')
    
    if not encrypted_id:
        messages.error(request, 'Product ID is required.')
        return redirect('shop')
    
    # ========== ADD ACCESS VALIDATION ==========
    # Check if this is a valid access (not direct)
    referer = request.META.get('HTTP_REFERER')
    
    # Skip validation for admin (optional)
    if request.user.is_authenticated and hasattr(request.user, 'role_id') and request.user.role_id == 1:
        pass  # Admin can bypass
    else:
        # Check if there's a valid referrer
        if not referer:
            messages.warning(request, 'Please browse products from our shop page.')
            return redirect('shop')
        
        # Check if referrer is from shop, home, or previous product
        valid_referrers = ['/shop/', '/', '/product-detail/']
        is_valid = False
        for valid in valid_referrers:
            if valid in referer:
                is_valid = True
                break
        
        if not is_valid:
            messages.warning(request, 'Please browse products from our shop page.')
            return redirect('shop')
    # ==========================================
    
    try:
        # Decrypt the ID
        bouquet_id = dec(str(encrypted_id))
        
        # Get bouquet with related data
        bouquet = Bouquet.objects.filter(
            id=bouquet_id, 
            is_active=1
        ).prefetch_related('occasions', 'images', 'reviews').first()
        
        if not bouquet:
            messages.error(request, 'Product not found.')
            return redirect('shop')
        
        # ========== TRACK RECENTLY VIEWED ==========
        if request.user.is_authenticated:
            try:
                from masters.models import RecentlyViewed
                
                # Update or create recently viewed entry
                RecentlyViewed.objects.update_or_create(
                    user=request.user,
                    bouquet=bouquet,
                    defaults={'viewed_at': timezone.now()}
                )
                
                # Keep only last 20 viewed items (optional cleanup)
                user_views = RecentlyViewed.objects.filter(user=request.user).order_by('-viewed_at')
                if user_views.count() > 20:
                    ids_to_delete = user_views.values_list('id', flat=True)[20:]
                    RecentlyViewed.objects.filter(id__in=list(ids_to_delete)).delete()
                    
            except ImportError:
                # Model not available yet
                pass
            except Exception as e:
                logger.warning(f"Failed to track recently viewed: {e}")
        # ===========================================================
        
        # Get all images
        images = bouquet.images.filter(is_active=1).order_by('id')
        
        # Get related products (same occasions)
        occasion_ids = bouquet.occasions.values_list('id', flat=True)
        related_bouquets = Bouquet.objects.filter(
            is_active=1,
            occasions__id__in=occasion_ids
        ).exclude(id=bouquet.id).distinct()[:4]
        
        # Add encrypted IDs and images to related products
        for related in related_bouquets:
            related.encrypted_id = enc(str(related.id))
            primary_image = related.images.filter(is_active=1).first()
            related.primary_image = primary_image.image_path if primary_image else None
        
        # Get admin user's WhatsApp number
        admin_user = CustomUser.objects.filter(role_id=1, is_active=True).first()
        admin_whatsapp = admin_user.phone if admin_user else '918805433102'
        
        # Get all active reviews for this bouquet
        all_reviews = bouquet.reviews.filter(is_active=1).select_related('user')
        
        # Check if current user has already reviewed
        user_review = None
        if request.user.is_authenticated:
            user_review = all_reviews.filter(user=request.user).first()
        
        # Get ALL reviews (including user's review) for pagination
        combined_reviews = list(all_reviews.order_by('-created_at'))
        
        # Paginate all reviews
        paginator = Paginator(combined_reviews, 5)
        page_number = request.GET.get('page')
        page_obj = paginator.get_page(page_number)
        
        # Calculate average rating
        avg_rating = all_reviews.aggregate(Avg('rating'))['rating__avg'] or 0
        total_reviews = all_reviews.count()
        
        context = {
            'bouquet': bouquet,
            'images': images,
            'related_bouquets': related_bouquets,
            'encrypted_id': encrypted_id,
            'reviews': page_obj,
            'page_obj': page_obj,
            'avg_rating': round(avg_rating, 1),
            'total_reviews': total_reviews,
            'user_review': user_review,
            'admin_whatsapp': admin_whatsapp,
            "MEDIA_URL": settings.MEDIA_URL,
        }
        return render(request, 'store/product_detail.html', context)
        
    except Exception as e:
        logger.exception(f"Error in product_detail: {str(e)}")
        messages.error(request, 'Something went wrong.')
        return redirect('shop')

@login_required
@require_POST
def add_review(request):
    """Add a review for a product"""
    try:
        bouquet_id = request.POST.get('bouquet_id')
        rating = request.POST.get('rating')
        comment = request.POST.get('comment', '').strip()
        
        # Validation
        if not bouquet_id or not rating or not comment:
            messages.error(request, 'All fields are required')
            return redirect(request.META.get('HTTP_REFERER', 'shop'))
        
        # Decrypt bouquet ID
        try:
            decrypted_id = dec(bouquet_id)
            bouquet = Bouquet.objects.get(id=decrypted_id, is_active=1)
        except:
            messages.error(request, 'Invalid product')
            return redirect('shop')
        
        # Validate rating
        try:
            rating = int(rating)
            if rating < 1 or rating > 5:
                raise ValueError
        except:
            messages.error(request, 'Invalid rating')
            return redirect(f"{reverse('product_detail')}?id={bouquet_id}")
        
        # Validate comment length
        if len(comment) < 10:
            messages.error(request, 'Review must be at least 10 characters')
            return redirect(f"{reverse('product_detail')}?id={bouquet_id}")
        if len(comment) > 500:
            messages.error(request, 'Review cannot exceed 500 characters')
            return redirect(f"{reverse('product_detail')}?id={bouquet_id}")
        
        # Check if user already reviewed
        existing_review = Review.objects.filter(bouquet=bouquet, user=request.user).first()
        if existing_review:
            messages.error(request, 'You have already reviewed this product')
            return redirect(f"{reverse('product_detail')}?id={bouquet_id}")
        
        # Create review
        Review.objects.create(
            bouquet=bouquet,
            user=request.user,
            rating=rating,
            comment=comment
        )
        
        messages.success(request, 'Thank you for your review!')
        return redirect(f"{reverse('product_detail')}?id={bouquet_id}")
        
    except Exception as e:
        logger.exception(f"Error in add_review: {str(e)}")
        messages.error(request, 'Something went wrong. Please try again.')
        return redirect(request.META.get('HTTP_REFERER', 'shop'))

# ------------------- HELPER FUNCTIONS -------------------

def get_or_create_cart(request):
    """Get or create cart based on user/session. Creates ONLY when needed."""
    if request.user.is_authenticated:
        cart, _ = Cart.objects.get_or_create(user=request.user)
        return cart

    if not request.session.session_key:
        request.session.save()

    cart, _ = Cart.objects.get_or_create(session_key=request.session.session_key)
    return cart

def get_cart_item_count(cart):
    """Get number of items in cart"""
    return CartItem.objects.filter(cart=cart).count()

def get_cart_total(cart):
    """Calculate cart total"""
    items = CartItem.objects.filter(cart=cart).select_related('bouquet')
    total = Decimal('0.00')
    
    for item in items:
        # Use price_at_add if available, otherwise use current bouquet price
        if item.price_at_add:
            price = item.price_at_add
        else:
            bouquet = item.bouquet
            price = bouquet.discount_price if bouquet.discount_price else bouquet.price
        total += price
    
    return total

def can_add_to_cart(cart):
    """Check if cart can accept more items (max 10)"""
    return get_cart_item_count(cart) < 10

def get_remaining_slots(cart):
    """Get remaining slots in cart"""
    return 10 - get_cart_item_count(cart)

def get_cart_items_details(cart):
    """Get cart items with bouquet details for display"""
    items = CartItem.objects.filter(cart=cart)
    cart_items = []
    
    for item in items:
        cart_items.append({
            'id': item.id,
            'encrypted_id': item.encrypted_id,
            'name': item.bouquet_name,
            'price': item.price_at_add,
            'image': item.bouquet_image,
            'slug': item.bouquet_slug,
            'item': item
        })
    
    return cart_items

# ------------------- CART OPERATIONS -------------------

import json
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import csrf_protect

@require_POST
@csrf_protect
def add_to_cart(request):
    """Add item to cart - handles JSON and form data"""
    try:
        logger.info(f"add_to_cart: method={request.method}, ct={request.content_type}, body={request.body[:200]}")
        encrypted_id = None
        
        # Try to get data from JSON first
        if request.content_type == 'application/json':
            try:
                data = json.loads(request.body)
                encrypted_id = data.get('bouquet_id')
            except json.JSONDecodeError:
                pass
        
        # If not JSON, read from POST form data only
        if not encrypted_id:
            encrypted_id = request.POST.get('bouquet_id')
        
        if not encrypted_id:
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'success': False, 'message': 'Invalid product'})
            messages.error(request, 'Invalid product')
            return redirect(request.META.get('HTTP_REFERER', 'shop'))
        
        # Verify product exists
        try:
            bouquet_id = dec(encrypted_id)
            bouquet = Bouquet.objects.filter(id=bouquet_id, is_active=1).first()
            
            if not bouquet:
                if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                    return JsonResponse({'success': False, 'message': 'Product not found'})
                messages.error(request, 'Product not found')
                return redirect('shop')
        except Exception as e:
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'success': False, 'message': 'Invalid product'})
            messages.error(request, 'Invalid product')
            return redirect('shop')
        
        # Get or create cart
        if request.user.is_authenticated:
            cart, created = Cart.objects.get_or_create(user=request.user)
        else:
            if not request.session.session_key:
                request.session.save()
            cart, _ = Cart.objects.get_or_create(session_key=request.session.session_key)
        
        # Check limits and duplicates
        if CartItem.objects.filter(cart=cart).count() >= 10:
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'success': False, 'message': 'Cart limit reached (maximum 10 items)'})
            messages.error(request, 'Cart limit reached (maximum 10 items)')
            return redirect(request.META.get('HTTP_REFERER', 'shop'))
        
        if CartItem.objects.filter(cart=cart, bouquet=bouquet).exists():
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'success': False, 'message': 'Item already in cart'})
            messages.warning(request, 'Item already in cart')
            return redirect(request.META.get('HTTP_REFERER', 'shop'))
        
        # Get primary image
        primary_image = bouquet.images.filter(is_active=1).first()
        image_path = primary_image.image_path if primary_image else ''
        
        # Determine price
        price_at_add = bouquet.discount_price if bouquet.discount_price else bouquet.price
        
        # Create cart item
        cart_item = CartItem.objects.create(
            cart=cart,
            bouquet=bouquet,
            bouquet_name=bouquet.name,
            bouquet_slug=bouquet.slug,
            bouquet_image=image_path,
            encrypted_id=encrypted_id,
            price_at_add=price_at_add
        )
        
        new_count = CartItem.objects.filter(cart=cart).count()
        
        # Return JSON for AJAX requests
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({
                'success': True,
                'message': f'"{bouquet.name}" added to cart',
                'cart_count': new_count
            })
        
        # Regular form submission
        messages.success(request, f'"{bouquet.name}" added to cart!')
        return redirect(request.META.get('HTTP_REFERER', 'shop'))
        
    except Exception as e:
        logger.exception(f"Error adding to cart: {e}")
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({'success': False, 'message': str(e)})
        messages.error(request, 'Something went wrong. Please try again.')
        return redirect(request.META.get('HTTP_REFERER', 'shop'))

@require_POST
def remove_from_cart(request):
    """Remove item from cart — never creates a cart"""
    try:
        data = json.loads(request.body)
        encrypted_id = data.get('bouquet_id')

        if not encrypted_id:
            return JsonResponse({'success': False, 'message': 'Invalid item'})

        # Read-only lookup — do not create a cart just to remove from it
        if request.user.is_authenticated:
            cart = Cart.objects.filter(user=request.user).first()
        else:
            sk = request.session.session_key
            cart = Cart.objects.filter(session_key=sk).first() if sk else None

        if not cart:
            return JsonResponse({'success': False, 'message': 'Cart not found'})

        # Try decryption first, fall back to raw encrypted_id
        try:
            bouquet_id = dec(encrypted_id)
            deleted, _ = CartItem.objects.filter(cart=cart, bouquet_id=bouquet_id).delete()
        except Exception:
            deleted, _ = CartItem.objects.filter(cart=cart, encrypted_id=encrypted_id).delete()

        if deleted:
            return JsonResponse({
                'success': True,
                'message': 'Item removed from cart',
                'cart_count': get_cart_item_count(cart),
                'cart_total': float(get_cart_total(cart)),
                'remaining_slots': get_remaining_slots(cart),
            })
        else:
            return JsonResponse({'success': False, 'message': 'Item not found in cart'})

    except Exception as e:
        return JsonResponse({'success': False, 'message': str(e)})
    
def get_cart_count(request):
    """AJAX endpoint to get cart count — never creates a cart"""
    if request.user.is_authenticated:
        cart = Cart.objects.filter(user=request.user).first()
    else:
        sk = request.session.session_key
        cart = Cart.objects.filter(session_key=sk).first() if sk else None
    count = get_cart_item_count(cart) if cart else 0
    return JsonResponse({'count': count})

@no_direct_access
@login_required
def checkout(request):
    """Checkout page (requires login)"""
    try:
        # Check if this is a buy now request
        buy_now_id = request.GET.get('buy_now')
        user = request.user
        
        # Get or create user profile
        profile, created = UserProfile.objects.get_or_create(user=user)
        
        if buy_now_id:
            # Buy now - show only this product
            try:
                bouquet_id = dec(buy_now_id)
                bouquet = Bouquet.objects.get(id=bouquet_id, is_active=1)
                
                primary_image = bouquet.images.filter(is_active=1).first()
                
                # Use Decimal consistently
                price = bouquet.discount_price if bouquet.discount_price else bouquet.price
                
                cart_items = [{
                    'encrypted_id': buy_now_id,
                    'bouquet_id': bouquet.id,  # Store bouquet ID for later
                    'name': bouquet.name,
                    'price': price,
                    'original_price': bouquet.price if bouquet.discount_price else None,
                    'discount_percent': bouquet.discount_percent,
                    'image': primary_image.image_path if primary_image else None,
                }]
                
                subtotal = price
                item_count = 1
                
            except Exception as e:
                print(f"Buy now error: {e}")
                messages.error(request, 'Product not found')
                return redirect('shop')
        else:
            # Normal checkout - show cart items
            try:
                cart = get_or_create_cart(request)
                
                if get_cart_item_count(cart) == 0:
                    messages.warning(request, 'Your cart is empty')
                    return redirect('cart_view')
                
                cart_items = get_cart_items_details(cart)
                subtotal = Decimal('0.00')
                
                # Calculate subtotal ensuring Decimal type
                for item in cart_items:
                    if isinstance(item['price'], float):
                        subtotal += Decimal(str(item['price']))
                    else:
                        subtotal += item['price']
                
                item_count = len(cart_items)
                
            except Exception as e:
                print(f"Cart checkout error: {e}")
                messages.error(request, 'Error loading your cart')
                return redirect('cart_view')
        
        # Free shipping calculation (from checkout page logic)
        free_shipping_threshold = 2000
        
        if subtotal >= free_shipping_threshold:
            shipping = Decimal('0.00')
            free_shipping_qualified = True
            remaining_for_free_shipping = 0
        else:
            shipping = Decimal('150.00')
            free_shipping_qualified = False
            remaining_for_free_shipping = free_shipping_threshold - subtotal
        
        total = subtotal + shipping
        
        # Pre-fill form with user data if available
        initial_data = {
            'email': user.email,
            'phone': user.phone or '',
            'first_name': user.first_name or '',
            'last_name': user.last_name or '',
            'address_line1': profile.address_line1 or '',
            'address_line2': profile.address_line2 or '',
            'landmark': profile.landmark or '',
            'city': profile.city or '',
            'state': profile.state or '',
            'pincode': profile.pincode or '',
            'country': profile.country or 'India',
        }
        
        context = {
            'cart_items': cart_items,
            'item_count': item_count,
            'subtotal': float(subtotal),
            'shipping': float(shipping),
            'total': float(total),
            'user': user,
            'profile': profile,
            'initial_data': initial_data,
            'MEDIA_URL': settings.MEDIA_URL,
            'is_buy_now': bool(buy_now_id),
            'buy_now_id': buy_now_id,  # Pass for form action
            'free_shipping_qualified': free_shipping_qualified,
            'free_shipping_threshold': free_shipping_threshold,
            'remaining_for_free_shipping': float(remaining_for_free_shipping),
        }
        
        return render(request, 'store/checkout.html', context)
        
    except Exception as e:
        print(f"Unexpected checkout error: {e}")
        messages.error(request, 'Something went wrong. Please try again.')
        return redirect('shop')

@no_direct_access
@login_required
def buy_now_checkout(request):
    """Checkout page for buy now - shows only the selected product"""
    encrypted_id = request.GET.get('id')
    
    if not encrypted_id:
        messages.error(request, 'Product not specified')
        return redirect('shop')
    
    try:
        # Decrypt and get the product
        bouquet_id = dec(encrypted_id)
        bouquet = Bouquet.objects.get(id=bouquet_id, is_active=1)
        
        # Get product details for checkout
        primary_image = bouquet.images.filter(is_active=1).first()
        
        # Create a single-item "cart" for checkout
        cart_items = [{
            'encrypted_id': encrypted_id,
            'name': bouquet.name,
            'price': float(bouquet.discount_price if bouquet.discount_price else bouquet.price),
            'original_price': float(bouquet.price) if bouquet.discount_price else None,
            'discount_percent': bouquet.discount_percent,
            'image': primary_image.image_path if primary_image else None,
        }]
        
        subtotal = cart_items[0]['price']
        shipping = Decimal('150.00') if subtotal < Decimal('999.00') else Decimal('0.00')
        tax = subtotal * Decimal('0.05')
        total = subtotal + shipping + tax
        
        context = {
            'cart_items': cart_items,
            'item_count': 1,
            'subtotal': float(subtotal),
            'shipping': float(shipping),
            'tax': float(tax),
            'total': float(total),
            'user': request.user,
            'MEDIA_URL': settings.MEDIA_URL,
            'is_buy_now': True,  # Flag to indicate this is a buy now checkout
            'product_id': encrypted_id,
        }
        
        return render(request, 'store/checkout.html', context)
        
    except Exception as e:
        messages.error(request, 'Product not found')
        return redirect('shop')

@no_direct_access    
def cart_view(request):
    try:
        if request.user.is_authenticated:
            cart = Cart.objects.filter(user=request.user).first()
        else:
            sk = request.session.session_key
            cart = Cart.objects.filter(session_key=sk).first() if sk else None

        if not cart:
            # render empty cart page without creating anything
            context = {
                'cart_items': [],
                'item_count': 0,
                'subtotal': 0,
                'shipping': 0,
                'tax': 0,
                'total': 0,
                'cart_limit': 10,
                'remaining_slots': 10,
                'cart_id': None,
                'free_shipping_threshold': 2000,
                'free_shipping_qualified': False,
                'remaining_for_free_shipping': 2000,
                'needs_shipping': False,
                'is_authenticated': request.user.is_authenticated,
                'MEDIA_URL': settings.MEDIA_URL,
            }
            return render(request, 'store/cart.html', context)

        cart_items = get_cart_items_details(cart)
        subtotal = sum(item['price'] for item in cart_items)
        
        # ===== SHIPPING CALCULATION =====
        SHIPPING_FEE = Decimal('50.00')  # ← Changed from 150 to 50

        free_shipping_threshold = 2000

        if subtotal >= free_shipping_threshold:
            shipping = Decimal('0.00')
            free_shipping_qualified = True
            remaining_for_free_shipping = 0
        else:
            shipping = SHIPPING_FEE  # Flat ₹50 for the entire order
            free_shipping_qualified = False
            remaining_for_free_shipping = free_shipping_threshold - subtotal

        # No tax
        tax = Decimal('0.00')

        # Total = subtotal + shipping (shipping added ONCE, not per item)
        total = subtotal + shipping
        
        # Store checkout redirect in session if user clicks checkout while not logged in
        if not request.user.is_authenticated:
            request.session['checkout_after_login'] = True
        
        # Get admin WhatsApp number
        admin_user = CustomUser.objects.filter(role_id=1, is_active=True).first()
        admin_whatsapp = admin_user.phone if admin_user else '918805433102'
        
        context = {
            'cart_items': cart_items,
            'item_count': len(cart_items),
            'subtotal': float(subtotal),
            'shipping': float(shipping),
            'tax': float(tax),
            'total': float(total),
            'cart_limit': 10,
            'remaining_slots': 10 - len(cart_items),
            'cart_id': cart.id,
            'free_shipping_threshold': free_shipping_threshold,
            'free_shipping_qualified': free_shipping_qualified,
            'remaining_for_free_shipping': float(remaining_for_free_shipping),
            'needs_shipping': shipping > 0,
            'is_authenticated': request.user.is_authenticated,
            'admin_whatsapp': admin_whatsapp,  # Add this
            'MEDIA_URL': settings.MEDIA_URL,
        }
        
        return render(request, 'store/cart.html', context)
    except Exception as e:
        logger.exception(f"Error in cart_view: {str(e)}")
        messages.error(request, 'Something went wrong while loading your cart.')
        return redirect('shop')

# ------------------- CART MERGE ON LOGIN -------------------

def merge_carts_on_login(request, old_session_key):
    """Called after login to merge guest cart with user cart"""
    if not request.user.is_authenticated or not old_session_key:
        return {'merged': 0, 'skipped': 0, 'total': 0}
    
    guest_cart = Cart.objects.filter(session_key=old_session_key).first()
    if not guest_cart or get_cart_item_count(guest_cart) == 0:
        return {'merged': 0, 'skipped': 0, 'total': 0}
    
    user_cart, _ = Cart.objects.get_or_create(user=request.user)
    guest_items = CartItem.objects.filter(cart=guest_cart).select_related('bouquet')
    
    merged_count = 0
    skipped_count = 0
    
    with transaction.atomic():
        for guest_item in guest_items:
            if not CartItem.objects.filter(cart=user_cart, bouquet=guest_item.bouquet).exists():
                if get_cart_item_count(user_cart) + merged_count >= 10:
                    skipped_count += 1
                    continue
                
                # Copy all details from guest item
                CartItem.objects.create(
                    cart=user_cart,
                    bouquet=guest_item.bouquet,
                    bouquet_name=guest_item.bouquet_name,
                    bouquet_slug=guest_item.bouquet_slug,
                    bouquet_image=guest_item.bouquet_image,
                    encrypted_id=guest_item.encrypted_id or enc(str(guest_item.bouquet.id)),
                    price_at_add=guest_item.price_at_add
                )
                merged_count += 1
        
        guest_cart.delete()
    
    return {
        'merged': merged_count,
        'skipped': skipped_count,
        'total': get_cart_item_count(user_cart)
    }
    
# ------------------- CART UTILITIES -------------------

@login_required
def clear_cart(request):
    """Clear all items from cart"""
    if request.method == 'POST':
        cart = get_or_create_cart(request)
        CartItem.objects.filter(cart=cart).delete()
        messages.success(request, 'Cart cleared successfully')
    
    return redirect('cart_view')

def update_cart_item_price(request, item_id):
    """Update cart item price to current bouquet price (admin utility)"""
    if request.method == 'POST' and request.user.is_staff:
        try:
            item = CartItem.objects.get(id=item_id)
            item.price_at_add = item.bouquet.discount_price if item.bouquet.discount_price else item.bouquet.price
            item.save()
            return JsonResponse({'success': True})
        except CartItem.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'Item not found'})
    
    return JsonResponse({'success': False, 'message': 'Unauthorized'})

def cart_modal(request):
    try:
        if request.user.is_authenticated:
            cart = Cart.objects.filter(user=request.user).first()
        else:
            sk = request.session.session_key
            cart = Cart.objects.filter(session_key=sk).first() if sk else None
        
        # Get items (limit to 3 for modal)
        items = CartItem.objects.filter(cart=cart).select_related('bouquet').prefetch_related('bouquet__images')[:3]
        
        # Get URLs using reverse
        from django.urls import reverse
        cart_url = reverse('cart_view')
        shop_url = reverse('shop')
        
        html = ''
        if items:
            for item in items:
                # Get first image safely
                first_image = item.bouquet.images.filter(is_active=1).first()
                image_path = first_image.image_path if first_image else ''
                image_url = f"{settings.MEDIA_URL}{image_path}" if image_path else ''
                
                html += f'''
                <div class="account-menu-item">
                    <div class="account-menu-icon">
                        <img src="{image_url}" 
                             style="width: 50px; height: 50px; object-fit: cover; border-radius: 8px;"
                             onerror="this.src='https://via.placeholder.com/50'">
                    </div>
                    <div class="account-menu-text">
                        <span class="account-menu-title">{item.bouquet.name}</span>
                        <span class="account-menu-desc">₹{item.price_at_add}</span>
                    </div>
                    <div class="account-menu-arrow">
                        <button class="btn btn-sm" style="color: #dc3545;" onclick="removeFromCartModal('{item.encrypted_id}')">
                            <i class="bi bi-trash"></i>
                        </button>
                    </div>
                </div>
                '''
            
            # Get total
            total = get_cart_total(cart) if cart else 0
            html += f'''
            <div class="mt-3 p-3" style="background: #f0e6ea; border-radius: 8px;">
                <div class="d-flex justify-content-between">
                    <span>Total:</span>
                    <span style="color: #8c0d4f; font-weight: bold;">₹{total}</span>
                </div>
            </div>
            <div class="d-grid gap-2 mt-3">
                <a href="{cart_url}" class="btn" style="background: #8c0d4f; color: white; border: none; padding: 10px; border-radius: 8px;">
                    View Full Cart
                </a>
            </div>
            '''
        else:
            html = f'''
            <div class="text-center py-4">
                <i class="bi bi-cart3" style="font-size: 48px; color: #8c0d4f; opacity: 0.5;"></i>
                <p class="mt-3">Your cart is empty</p>
                <a href="{shop_url}" class="btn mt-2" style="background: #8c0d4f; color: white; border: none; padding: 8px 20px; border-radius: 8px;">
                    Continue Shopping
                </a>
            </div>
            '''
        
        return HttpResponse(html)
        
    except Exception as e:
        print(f"Error in cart_modal: {e}")
        import traceback
        traceback.print_exc()
        
        from django.urls import reverse
        shop_url = reverse('shop')
        
        return HttpResponse(f'''
        <div class="text-center py-4">
            <i class="bi bi-exclamation-triangle" style="font-size: 48px; color: #dc3545; opacity: 0.5;"></i>
            <p class="mt-3 text-danger">Could not load your cart</p>
            <a href="{shop_url}" class="btn mt-2" style="background: #8c0d4f; color: white;">
                Continue Shopping
            </a>
        </div>
        ''')
        
@no_direct_access
@login_required
@require_POST
def place_order(request):
    """Place order after checkout"""
    try:
        user = request.user
        profile = user.profile
        
        # Get form data
        email = request.POST.get('email', '').strip()
        phone = request.POST.get('phone', '').strip()
        first_name = request.POST.get('first_name', '').strip()
        last_name = request.POST.get('last_name', '').strip()
        address_line1 = request.POST.get('address_line1', '').strip()
        address_line2 = request.POST.get('address_line2', '').strip()
        landmark = request.POST.get('landmark', '').strip()
        city = request.POST.get('city', '').strip()
        state = request.POST.get('state', '').strip()
        pincode = request.POST.get('pincode', '').strip()
        country = request.POST.get('country', 'India').strip()
        
        # Get delivery and payment from checkout page
        delivery_option = 'standard'
        payment_method = 'cod'
        notes = request.POST.get('notes', '').strip()
        
        # Check if this is a buy now request
        buy_now_id = request.POST.get('buy_now_id') or request.GET.get('buy_now')
        
        # Validation
        import re
        errors = []
        
        if not email or not re.match(r'^[^\s@]+@[^\s@]+\.[^\s@]+$', email):
            errors.append('Valid email is required.')
        
        if not phone or not re.match(r'^\d{10}$', phone):
            errors.append('Valid 10-digit phone number is required.')
        
        if not first_name:
            errors.append('First name is required.')
        
        if not last_name:
            errors.append('Last name is required.')
        
        if not address_line1:
            errors.append('Address is required.')
        
        if not city:
            errors.append('City is required.')
        
        if not state:
            errors.append('State is required.')
        
        if not pincode or not re.match(r'^\d{6}$', pincode):
            errors.append('Valid 6-digit pincode is required.')
        
        if errors:
            for error in errors:
                messages.error(request, error)
            if buy_now_id:
                return redirect(f"{reverse('checkout')}?buy_now={buy_now_id}")
            else:
                return redirect('checkout')
        
        with transaction.atomic():
            # Calculate order totals
            if buy_now_id:
                # Buy now - single product
                try:
                    bouquet_id = dec(buy_now_id)
                    bouquet = Bouquet.objects.get(id=bouquet_id, is_active=1)
                    
                    price = bouquet.discount_price if bouquet.discount_price else bouquet.price
                    subtotal = price
                    
                    order_items_data = [{
                        'bouquet': bouquet,
                        'bouquet_name': bouquet.name,
                        'bouquet_slug': bouquet.slug,
                        'price': price,
                        'original_price': bouquet.price if bouquet.discount_price else None,
                        'discount_percent': bouquet.discount_percent or 0,
                    }]
                    
                except Exception as e:
                    messages.error(request, 'Product not found.')
                    return redirect('shop')
            else:
                # Normal checkout - get cart items
                cart = get_or_create_cart(request)
                cart_items = CartItem.objects.filter(cart=cart).select_related('bouquet')
                
                if not cart_items.exists():
                    messages.error(request, 'Your cart is empty.')
                    return redirect('cart_view')
                
                subtotal = Decimal('0.00')
                order_items_data = []
                
                for item in cart_items:
                    bouquet = item.bouquet
                    price = item.price_at_add
                    subtotal += price
                    
                    order_items_data.append({
                        'bouquet': bouquet,
                        'bouquet_name': bouquet.name,
                        'bouquet_slug': bouquet.slug,
                        'price': price,
                        'original_price': bouquet.price if bouquet.discount_price else None,
                        'discount_percent': bouquet.discount_percent or 0,
                    })
            
            # Calculate shipping
            free_shipping_threshold = 2000
            if subtotal >= free_shipping_threshold:
                shipping = Decimal('0.00')
            else:
                shipping = Decimal('150.00')
            
            total = subtotal + shipping
            
            # Create order
            order = Order.objects.create(
                user=user,
                email=email,
                phone=phone,
                first_name=first_name,
                last_name=last_name,
                address_line1=address_line1,
                address_line2=address_line2 or None,
                landmark=landmark or None,
                city=city,
                state=state,
                pincode=pincode,
                country=country,
                delivery_option=delivery_option,
                delivery_charge=shipping,
                payment_method=payment_method,
                order_notes=notes or None,
                subtotal=subtotal,
                total=total,
                status='pending',
                payment_status='pending'
            )
            
            # Create order items
            for item_data in order_items_data:
                OrderItem.objects.create(
                    order=order,
                    bouquet=item_data['bouquet'],
                    bouquet_name=item_data['bouquet_name'],
                    bouquet_slug=item_data['bouquet_slug'],
                    price=item_data['price'],
                    original_price=item_data['original_price'],
                    discount_percent=item_data['discount_percent']
                )
            
            # Clear the cart (only for normal checkout)
            if not buy_now_id:
                CartItem.objects.filter(cart=cart).delete()
                cart.delete()
            
            # Update user profile with the new address if it was empty
            profile_updated = False
            if not profile.address_line1:
                profile.address_line1 = address_line1
                profile.address_line2 = address_line2 or None
                profile.landmark = landmark or None
                profile.city = city
                profile.state = state
                profile.pincode = pincode
                profile.country = country
                profile_updated = True
            
            # Update user basic info if empty
            user_updated = False
            if not user.first_name:
                user.first_name = first_name
                user_updated = True
            
            if not user.last_name:
                user.last_name = last_name
                user_updated = True
            
            if not user.phone:
                user.phone = phone
                user_updated = True
            
            if profile_updated:
                profile.save()
            
            if user_updated:
                user.save()
        
        # After creating the order successfully
        encrypted_order_id = enc(str(order.id))

        # Send confirmation email
        try:
            send_order_confirmation_email(order, order_items_data, encrypted_order_id)
        except Exception as email_error:
            logger.warning(f"Failed to send confirmation email: {email_error}")
            # Don't fail the order if email fails

        messages.success(request, f'Order placed successfully! Order #{order.order_number}')
        return redirect('order_confirmation', order_id=encrypted_order_id)
        
    except Exception as e:
        logger.exception(f"Error placing order: {e}")
        messages.error(request, 'Failed to place order. Please try again.')
        if buy_now_id:
            return redirect(f"{reverse('checkout')}?buy_now={buy_now_id}")
        else:
            return redirect('checkout')

@no_direct_access
@login_required
def order_confirmation(request, order_id):
    """Show order confirmation after successful order"""
    try:
        # Decrypt the order ID
        decrypted_id = dec(str(order_id))
        
        # Get the order and verify it belongs to the logged-in user
        order = Order.objects.get(id=decrypted_id, user=request.user)
        
        # Get order items with bouquet details
        order_items = order.items.all().select_related('bouquet')
        
        # Encrypt order ID for any links
        encrypted_order_id = enc(str(order.id))
        
        context = {
            'order': order,
            'order_items': order_items,
            'encrypted_order_id': encrypted_order_id,
        }
        return render(request, 'store/order_confirmation.html', context)
        
    except Order.DoesNotExist:
        messages.error(request, 'Order not found.')
        return redirect('shop')
    except Exception as e:
        logger.exception(f"Error in order_confirmation: {e}")
        messages.error(request, 'Something went wrong. Please try again.')
        return redirect('shop')